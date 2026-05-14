"""
Page 1 — Live Pipeline.

Two tabs:
  - Process Excel File — batch import + run the full pipeline on every contact.
  - Unified Search    — single search panel (entity name + type + country +
                        sector). Combines Scout discoveries with existing
                        contacts.db matches. Selectable list → process selected
                        → save to CRM with editable email.
"""

from __future__ import annotations

import tempfile
import time
from datetime import date
from pathlib import Path

import streamlit as st

from agents import classifier, messenger, scout, trojan_horse
from skills import llm_client
from dashboard import db
from dashboard.styling import (
    BG_SECONDARY, PRIMARY,
    flag_for, tier_badge,
)
import run_pipeline

ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_DIR = ROOT / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

PRICE_INPUT_PER_MTOK = 3.0
PRICE_OUTPUT_PER_MTOK = 15.0

COUNTRY_OPTIONS = [
    "Any", "Spain", "Portugal", "Italy", "France", "Germany", "Austria",
    "Ireland", "United Kingdom", "Greece", "Latvia", "Netherlands",
    "Belgium", "Denmark", "Sweden", "Finland", "Poland", "Slovakia",
    "Hungary", "Czechia", "Romania", "Bulgaria", "Switzerland",
    "Estonia", "Lithuania", "Croatia", "Slovenia", "Cyprus", "Malta",
    "Luxembourg", "Turkey",
]

ENTITY_TYPES = [
    "Any", "University", "Research Center", "SME/Startup",
    "Large Company", "Public Body", "NGO",
]


def _estimate_cost(in_tok: int, out_tok: int) -> float:
    return in_tok * PRICE_INPUT_PER_MTOK / 1_000_000 + out_tok * PRICE_OUTPUT_PER_MTOK / 1_000_000


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------


def render() -> None:
    st.title("🌿 SUN INT SDR — AI Commercial Department")
    st.caption("artica+i — EU R&D Project Management Services")

    tab_a, tab_b = st.tabs(["📂  Process Excel File", "🔎  Unified Search"])
    with tab_a:
        _excel_mode()
    with tab_b:
        _unified_search_mode()


# ---------------------------------------------------------------------------
# Excel batch
# ---------------------------------------------------------------------------


def _excel_mode() -> None:
    st.subheader("Process a contact list end-to-end")
    st.caption(
        "Upload an Excel. SUN INT SDR classifies each contact, generates a Trojan "
        "Horse value proposition, drafts a personalized email, and writes "
        "everything to the CRM."
    )

    col_l, col_r = st.columns([2, 1])
    with col_l:
        uploaded = st.file_uploader("Excel file (.xlsx)", type=["xlsx"], key="excel_upload")
    with col_r:
        fmt = st.radio(
            "Layout", options=["partner", "simple"],
            format_func=lambda x: "Partner (horizontal)" if x == "partner" else "Simple (vertical)",
            key="excel_format",
        )

    c1, c2 = st.columns([1, 1])
    with c1:
        limit = st.number_input("Limit (0 = all)", min_value=0, max_value=200, value=3, step=1, key="excel_limit")
    with c2:
        st.write("")
        run_btn = st.button("▶  Run pipeline", type="primary", use_container_width=True, disabled=uploaded is None)

    if not run_btn:
        return
    if uploaded is None:
        st.warning("Upload a file first.")
        return

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(uploaded.read())
        tmp_path = Path(tmp.name)

    try:
        contacts = (
            run_pipeline.process_partner_excel(tmp_path)
            if fmt == "partner"
            else run_pipeline.process_simple_excel(tmp_path)
        )
    except Exception as e:
        st.error(f"Failed to parse Excel: {e}")
        return
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass

    st.success(f"Parsed {len(contacts)} contacts")
    if limit and limit < len(contacts):
        contacts = contacts[: int(limit)]
        st.caption(f"Limit applied — processing first {len(contacts)}")

    llm_client.reset_session_totals()
    started = time.time()
    progress = st.progress(0.0)
    cost_ph = st.empty()
    results: list[dict] = []

    for i, raw in enumerate(contacts, 1):
        title = (
            f"{flag_for(raw.get('country'))}  "
            f"{raw.get('entity_name','?')}  ·  "
            f"{raw.get('contact_name') or '(no contact)'}"
        )
        with st.status(title, expanded=True) as status:
            try:
                processed = _run_full_pipeline(raw, ui=True)
                if processed.get("email_subject"):
                    cid = db.upsert_contact(processed, source=processed.get("source") or "partner_excel")
                    processed["_db_id"] = cid
                results.append(processed)
                status.update(label=f"✓ {raw.get('entity_name','?')}", state="complete")
            except Exception as e:
                st.error(f"Error: {e}")
                results.append({**raw, "_error": str(e)})
                status.update(label=f"✗ {raw.get('entity_name','?')}", state="error")

        progress.progress(i / len(contacts))
        totals = llm_client.session_totals()
        cost_ph.caption(
            f"💰 API cost: ${_estimate_cost(totals['input_tokens'], totals['output_tokens']):.4f}  ·  "
            f"{totals['calls']} calls  ·  "
            f"{totals['input_tokens']:,} in / {totals['output_tokens']:,} out tokens"
        )

    elapsed = time.time() - started
    totals = llm_client.session_totals()
    final_cost = _estimate_cost(totals["input_tokens"], totals["output_tokens"])

    st.markdown("---")
    st.subheader("✅ Run complete")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Contacts", len(results))
    m2.metric("Emails generated", sum(1 for r in results if r.get("email_subject")))
    m3.metric("Time", f"{elapsed:.1f}s")
    m4.metric("API cost", f"${final_cost:.4f}")
    m5.metric("Per contact", f"${final_cost / max(len(results),1):.4f}")

    today = date.today().strftime("%Y%m%d")
    out_path = OUTPUT_DIR / f"outreach_{today}.xlsx"
    run_pipeline.write_outreach_xlsx(results, out_path)
    with open(out_path, "rb") as f:
        st.download_button(
            "⬇  Download outreach Excel",
            data=f.read(), file_name=out_path.name,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    _crm_handoff_panel(results, label_prefix="Excel batch")


def _run_full_pipeline(raw: dict, *, ui: bool = False) -> dict:
    """Classify → trojan horse → email. Renders Streamlit progress when ui=True."""
    if ui:
        st.write("🔍 **Classifying relationship...**")
    classified = classifier.classify_contact(raw)
    if ui:
        st.markdown(tier_badge(classified["tier"], classified["tier_label"]), unsafe_allow_html=True)
        st.caption(classified["outreach_approach"])
        st.write("🎯 **Generating value proposition...**")
    with_inputs = trojan_horse.generate_trojan_horse(classified)
    if ui and with_inputs.get("trojan_horse"):
        st.markdown(f"**Trojan Horse:** {with_inputs['trojan_horse']}")
    if ui:
        st.write("✉️ **Drafting personalized email...**")
    with_email = messenger.draft_email(with_inputs)
    if ui and with_email.get("email_subject"):
        st.markdown(f"**Subject:** {with_email['email_subject']}")
        st.caption(
            f"Language: {with_email.get('email_language','?')} · "
            f"{len(with_email.get('email_body','').split())} words"
        )
    return with_email


# ---------------------------------------------------------------------------
# Unified search mode (P1)
# ---------------------------------------------------------------------------


def _unified_search_mode() -> None:
    st.subheader("Unified search — entity / type / country / sector")
    st.caption(
        "Fill any combination of fields. SUN INT SDR runs Scout to discover new "
        "matches AND searches the existing CRM. Each result is one entity — "
        "expand to pick contacts and add them to your Entity Cards."
    )

    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            entity_name = st.text_input(
                "Entity name (optional)",
                key="us_entity",
                placeholder="e.g. CREDA, IRTA, CSIC...",
            )
        with c2:
            entity_type = st.selectbox(
                "Entity type",
                ENTITY_TYPES,
                index=0,
                key="us_type",
            )

        c3, c4 = st.columns(2)
        with c3:
            country = st.selectbox(
                "Country",
                COUNTRY_OPTIONS,
                index=0,
                key="us_country",
            )
        with c4:
            sector = st.text_input(
                "Sector / Research area (optional)",
                key="us_sector",
                placeholder="e.g. Biotech, Agri-food, Environmental...",
            )

        col_btn, col_info = st.columns([1, 4])
        with col_btn:
            search_clicked = st.button(
                "🔍  Search",
                type="primary",
                use_container_width=True,
                key="us_search_btn",
            )
        with col_info:
            st.caption(
                "_At least one field must be filled. Quality > quantity — "
                "SUN INT SDR returns whatever matches all criteria, deduplicated._"
            )

    if search_clicked:
        _run_unified_search(
            entity_name=entity_name.strip(),
            entity_type=None if entity_type == "Any" else entity_type,
            country=None if country == "Any" else country,
            sector=sector.strip() or None,
        )

    _render_search_results()


def _run_unified_search(
    *,
    entity_name: str | None,
    entity_type: str | None,
    country: str | None,
    sector: str | None,
) -> None:
    if not any([entity_name, entity_type, country, sector]):
        st.warning("Please fill at least one search field before clicking Search.")
        return

    with st.status("🛰  Running Scout + searching CRM...", expanded=True) as status:
        scout_entities: list[dict] = []
        scout_notes = ""
        scout_returned = 0
        scout_filtered = 0
        try:
            scout_result = scout.discover_entities_unified(
                entity_name=entity_name,
                entity_type=entity_type,
                country=country,
                sector=sector,
                desired_count=15,
            )
            scout_entities = scout_result.get("entities", [])
            scout_notes = scout_result.get("search_notes", "")
            scout_returned = scout_result.get("total_returned", len(scout_entities))
            scout_filtered = scout_result.get("filtered_out", 0)
            st.write(
                f"🛰  Scout returned **{scout_returned}** candidates · "
                f"**{len(scout_entities)}** passed validation"
                + (f" (filtered out {scout_filtered})" if scout_filtered else "")
            )
            if scout_notes:
                st.caption(f"_{scout_notes}_")
        except Exception as e:
            st.error(f"Scout discovery failed: {e}")

        crm_entities = _search_crm_entities(entity_name, country, sector)
        st.write(f"📒 CRM matches: **{len(crm_entities)}** entities")

        merged = _merge_entity_results(scout_entities, crm_entities)
        st.session_state["us_results"] = merged
        st.session_state["us_search_meta"] = {
            "filters": {
                "entity_name": entity_name,
                "entity_type": entity_type,
                "country": country,
                "sector": sector,
            },
            "scout_returned": scout_returned,
            "scout_filtered": scout_filtered,
            "crm_matches": len(crm_entities),
        }
        # Reset selection state
        for k in list(st.session_state.keys()):
            if k.startswith(("us_pick_", "us_show_contacts_")):
                st.session_state[k] = False
        st.session_state.pop("us_add_summary", None)
        status.update(
            label=f"✓ {len(merged)} unique entities ({len(scout_entities)} scout + {len(crm_entities)} CRM)",
            state="complete",
        )


def _search_crm_entities(
    entity_name: str | None,
    country: str | None,
    sector: str | None,
) -> list[dict]:
    """Keyword search across the v2 entities table — returns full entity dicts."""
    name_q = (entity_name or "").lower().strip()
    country_q = (country or "").lower().strip()
    sector_q = (sector or "").lower().strip()
    if not any([name_q, country_q, sector_q]):
        return []

    out: list[dict] = []
    for ent in db.get_all_entities():
        ent_name = (ent.get("entity_name") or "").lower()
        short = (ent.get("short_name") or "").lower()
        ctry = (ent.get("country") or "").lower()
        sect_blob = " ".join([
            str(ent.get("sector") or ""),
            str(ent.get("description") or ""),
            str(ent.get("projects") or ""),
        ]).lower()

        match = False
        if name_q and (name_q in ent_name or name_q in short):
            match = True
        if country_q and country_q in ctry:
            match = True
        if sector_q and sector_q in sect_blob:
            match = True
        if match:
            out.append(ent)
    return out


def _merge_entity_results(
    scout_entities: list[dict],
    crm_entities: list[dict],
) -> list[dict]:
    """
    Deduplicate Scout + CRM entities into a single canonical list.

    Each result is keyed by the matched CRM entity_id when possible (PIC >
    acronym > exact/fuzzy name); brand-new Scout candidates get a synthetic
    'new:<name>' key. Returns dicts shaped for the entity-card renderer.
    """
    by_key: dict[str, dict] = {}

    def _key_for_entity(entity_id: str) -> str:
        return f"crm:{entity_id}"

    # 1. Seed with CRM entities (full v2 records).
    for ent in crm_entities:
        eid = ent.get("entity_id")
        if not eid:
            continue
        by_key[_key_for_entity(eid)] = _entity_card_from_crm(ent)

    # 2. Fold Scout candidates in — match to a CRM entity if one exists,
    #    otherwise add them as a new candidate row.
    for s in scout_entities:
        name = (s.get("name") or "").strip()
        if not name:
            continue
        match = db.find_entity_by_dedup_keys(
            short_name=s.get("short_name") or None,
            entity_name=name,
        )
        if match:
            key = _key_for_entity(match["entity_id"])
            existing = by_key.get(key)
            if not existing:
                existing = _entity_card_from_crm(match)
                by_key[key] = existing
            # enrich CRM record with Scout intel that's missing
            if not existing.get("type") and s.get("type"):
                existing["type"] = s["type"]
            if not existing.get("sector") and s.get("sector"):
                existing["sector"] = s["sector"]
            if not existing.get("description") and s.get("why_relevant"):
                existing["description"] = s["why_relevant"]
            existing["from_scout"] = True
            existing["match_badges"] = s.get("match_badges") or existing.get("match_badges") or []
            existing["known_eu_projects"] = (
                existing.get("known_eu_projects") or s.get("known_eu_projects") or []
            )
        else:
            new_key = f"new:{name.strip().lower()}"
            if new_key in by_key:
                continue
            by_key[new_key] = {
                "entity_id": None,
                "name": name,
                "short_name": s.get("short_name") or "",
                "country": s.get("country") or "",
                "type": s.get("type") or "",
                "sector": s.get("sector") or "",
                "description": s.get("why_relevant") or "",
                "in_crm": False,
                "from_scout": True,
                "known_eu_projects": s.get("known_eu_projects") or [],
                "match_badges": s.get("match_badges") or [],
                "projects_blob": "",
            }

    return sorted(
        by_key.values(),
        key=lambda r: (not r["in_crm"], (r["name"] or "").lower()),
    )


def _entity_card_from_crm(ent: dict) -> dict:
    """Project a v2 entity row into the dict shape the result renderer expects."""
    return {
        "entity_id": ent.get("entity_id"),
        "name": ent.get("entity_name"),
        "short_name": ent.get("short_name") or "",
        "country": ent.get("country") or "",
        "type": ent.get("entity_type") or "",
        "sector": ent.get("sector") or "",
        "description": ent.get("description") or "",
        "projects_blob": ent.get("projects") or "",
        "in_crm": True,
        "from_scout": False,
        "known_eu_projects": [],
        "match_badges": [],
        "pic_number": ent.get("pic_number") or "",
        "website": ent.get("website") or "",
    }


def _render_search_results() -> None:
    results = st.session_state.get("us_results") or []
    meta = st.session_state.get("us_search_meta")

    # Empty-state messaging — only after a search has actually run
    if not results and meta:
        st.markdown("---")
        filters_used = [
            f"**{k.replace('_', ' ').title()}**: {v}"
            for k, v in (meta.get("filters") or {}).items()
            if v
        ]
        st.warning(
            "❌ **No results found matching all selected criteria.**  \n"
            "Try broadening your search by removing one filter."
        )
        if filters_used:
            st.caption("Filters used: " + " · ".join(filters_used))
        if meta.get("scout_returned") and not meta.get("scout_filtered"):
            st.caption(
                f"_Scout returned {meta['scout_returned']} candidates but none "
                f"survived strict matching. Quality > quantity._"
            )
        elif meta.get("scout_filtered"):
            st.caption(
                f"_Scout returned {meta['scout_returned']} candidates; "
                f"{meta['scout_filtered']} were filtered out for not matching all criteria._"
            )
        return

    if not results:
        return

    # Resolve the contact list per entity ONCE so checkbox keys stay stable.
    entity_contacts = _resolve_contacts_per_entity(results)
    selectable_keys = [
        f"us_pick_{eidx}_{cidx}"
        for eidx, cs in enumerate(entity_contacts)
        for cidx in range(len(cs))
    ]

    st.markdown("---")

    # Add-confirmation banner
    summary = st.session_state.get("us_add_summary")
    if summary:
        added = summary.get("contacts_added", 0)
        touched = summary.get("entities_touched", 0)
        errs = summary.get("errors") or []
        if added or touched:
            st.success(
                f"✅ Added {added} contact{'s' if added != 1 else ''} to "
                f"{touched} entity card{'s' if touched != 1 else ''}. "
                "Go to **Pipeline & CRM** to review and create leads."
            )
        for msg in errs:
            st.error(msg)
        if not added and not touched and not errs:
            st.warning("Nothing was added — no contacts were selected.")
        if st.button("→ Open Pipeline & CRM", key="us_goto_crm_after_add", type="primary"):
            st.session_state["nav_page"] = "Pipeline & CRM"
            st.rerun()
        st.markdown("---")

    st.subheader(f"Results — {len(results)} entit{'y' if len(results) == 1 else 'ies'}")

    # Global selection controls
    bc1, bc2, _ = st.columns([1, 1, 4])
    with bc1:
        if st.button("☑ Select All", key="us_select_all", disabled=not selectable_keys):
            for k in selectable_keys:
                st.session_state[k] = True
            st.rerun()
    with bc2:
        if st.button("☐ Deselect All", key="us_deselect_all", disabled=not selectable_keys):
            for k in selectable_keys:
                st.session_state[k] = False
            st.rerun()

    for eidx, e in enumerate(results):
        contacts = entity_contacts[eidx]
        _render_entity_search_card(e, contacts, eidx)

    # Tally selected contacts (across all entities)
    n_selected = sum(1 for k in selectable_keys if st.session_state.get(k))

    st.markdown("---")
    cta_label = f"➕  Add to Entity Cards ({n_selected})"
    if st.button(
        cta_label,
        type="primary",
        disabled=n_selected == 0,
        use_container_width=True,
        key="us_add_to_cards_btn",
    ):
        _add_selected_contacts_to_cards(results, entity_contacts)


def _resolve_contacts_per_entity(results: list[dict]) -> list[list[dict]]:
    """For each result entity, fetch its DB contacts (or empty list)."""
    out: list[list[dict]] = []
    for e in results:
        eid = e.get("entity_id")
        if eid:
            out.append(db.get_contacts_for_entity(eid))
        else:
            out.append([])
    return out


def _render_entity_search_card(entity: dict, contacts: list[dict], eidx: int) -> None:
    with st.container(border=True):
        # ---- entity header (no trojan horse, no email drafts, no past projects) ----
        head = f"**{entity['name']}**"
        if entity.get("short_name"):
            head += f"  ·  _{entity['short_name']}_"
        head += f"  ·  {flag_for(entity.get('country'))} {entity.get('country', '—')}"
        if entity.get("type"):
            head += (
                f"  ·  <span style='background:{BG_SECONDARY};color:#1a1a1a;"
                f"padding:2px 8px;border-radius:5px;font-size:0.78rem;"
                f"font-weight:600;'>{entity['type']}</span>"
            )
        if entity.get("in_crm"):
            head += (
                f"  ·  <span style='background:{PRIMARY};color:#FFFFFF;"
                f"padding:2px 8px;border-radius:5px;font-size:0.78rem;"
                f"font-weight:600;'>Already in pipeline</span>"
            )
        st.markdown(head, unsafe_allow_html=True)

        if entity.get("sector"):
            st.caption(f"🔬 {entity['sector']}")

        badges = entity.get("match_badges") or []
        if badges:
            badge_html = " ".join(
                f"<span style='background:{PRIMARY};color:#FFFFFF;"
                f"padding:2px 8px;border-radius:5px;font-size:0.72rem;"
                f"font-weight:600;margin-right:4px;'>{b}</span>"
                for b in badges
            )
            st.markdown(badge_html, unsafe_allow_html=True)

        # ---- contact toggle / list ----
        toggle_key = f"us_show_contacts_{eidx}"
        if entity.get("in_crm"):
            label = (
                f"👥 {'Hide' if st.session_state.get(toggle_key) else 'Show'} "
                f"Contacts ({len(contacts)})"
            )
            tcol, _ = st.columns([2, 6])
            with tcol:
                if st.button(label, key=f"us_toggle_{eidx}", use_container_width=True):
                    st.session_state[toggle_key] = not st.session_state.get(toggle_key, False)
                    st.rerun()

            if st.session_state.get(toggle_key):
                _render_entity_contacts_table(entity, contacts, eidx)
        else:
            # Brand-new entity discovered by Scout — no contacts in DB yet.
            ec1, ec2 = st.columns([3, 2])
            with ec1:
                st.caption(
                    "_No contacts in database._ Add this entity now and add "
                    "contacts later from the CRM."
                )
            with ec2:
                if st.button(
                    "➕ Add Entity",
                    key=f"us_add_entity_{eidx}",
                    use_container_width=True,
                ):
                    eid = db.upsert_entity(
                        entity_name=entity["name"],
                        country=entity.get("country") or None,
                        short_name=entity.get("short_name") or None,
                        entity_type=entity.get("type") or None,
                        sector=entity.get("sector") or None,
                        description=entity.get("description") or None,
                    )
                    # patch the in-memory result so the card updates immediately
                    entity["entity_id"] = eid
                    entity["in_crm"] = True
                    # nudge the cached results list
                    st.session_state["us_results"] = st.session_state.get("us_results") or []
                    st.toast(f"Added {entity['name']} to Entity Cards ✓")
                    st.rerun()


def _render_entity_contacts_table(entity: dict, contacts: list[dict], eidx: int) -> None:
    if not contacts:
        st.info(
            "No contacts found in our database. Add contacts manually or use "
            "Apollo.io enrichment when available."
        )
        return

    # Per-entity Select / Deselect All
    cb_keys = [f"us_pick_{eidx}_{cidx}" for cidx in range(len(contacts))]
    sa1, sa2, _ = st.columns([1, 1, 4])
    with sa1:
        if st.button("☑ Select all", key=f"us_ent_select_{eidx}", use_container_width=True):
            for k in cb_keys:
                st.session_state[k] = True
            st.rerun()
    with sa2:
        if st.button("☐ Deselect all", key=f"us_ent_deselect_{eidx}", use_container_width=True):
            for k in cb_keys:
                st.session_state[k] = False
            st.rerun()

    # Header row
    h = st.columns([0.5, 2.2, 1.8, 2.4, 1.8, 1.2, 1.6])
    h[0].markdown("**Sel**")
    h[1].markdown("**Contact Name**")
    h[2].markdown("**Role / Position**")
    h[3].markdown("**Email**")
    h[4].markdown("**Research Group**")
    h[5].markdown("**Phone**")
    h[6].markdown("**Projects**")

    for cidx, person in enumerate(contacts):
        cols = st.columns([0.5, 2.2, 1.8, 2.4, 1.8, 1.2, 1.6])
        with cols[0]:
            st.checkbox(
                " ",
                key=f"us_pick_{eidx}_{cidx}",
                value=st.session_state.get(f"us_pick_{eidx}_{cidx}", False),
                label_visibility="collapsed",
            )
        cols[1].markdown(person.get("contact_name") or "—")
        cols[2].write(person.get("contact_role") or "—")
        cols[3].write(person.get("contact_email") or "—")
        cols[4].write(person.get("research_group") or "—")
        cols[5].write(person.get("contact_phone") or "—")
        cols[6].write(person.get("project_name") or "—")


def _add_selected_contacts_to_cards(
    results: list[dict],
    entity_contacts: list[list[dict]],
) -> None:
    """
    Add selected contacts to the v2 entities/contacts tables. No classification,
    no trojan horse, no email drafting — those happen later when the user
    clicks 'Create Lead' in the CRM.

    Re-checks entity dedup at click time (PIC > acronym > name) in case the
    search merge missed a match. Tolerant of missing fields — Scout candidates
    can have empty country/type/sector and we don't want to crash on them.
    """
    contacts_added = 0
    entities_touched: set[str] = set()
    errors: list[str] = []

    for eidx, entity in enumerate(results):
        if eidx >= len(entity_contacts):
            continue
        contacts_at_entity = entity_contacts[eidx]
        chosen_idxs = [
            cidx for cidx in range(len(contacts_at_entity))
            if st.session_state.get(f"us_pick_{eidx}_{cidx}")
        ]
        if not chosen_idxs:
            continue

        entity_name = (entity.get("name") or "").strip()
        if not entity_name:
            errors.append(f"Skipped result #{eidx + 1}: missing entity name.")
            continue

        eid = entity.get("entity_id")

        # Defensive re-check: even when the entity wasn't merged at search time,
        # try to match against an existing CRM row before creating a duplicate.
        if not eid:
            match = db.find_entity_by_dedup_keys(
                pic_number=entity.get("pic_number") or None,
                short_name=entity.get("short_name") or None,
                entity_name=entity_name,
            )
            if match:
                eid = match.get("entity_id")

        if not eid:
            try:
                eid = db.upsert_entity(
                    entity_name=entity_name,
                    country=entity.get("country") or None,
                    short_name=entity.get("short_name") or None,
                    entity_type=entity.get("type") or None,
                    pic_number=entity.get("pic_number") or None,
                    website=entity.get("website") or None,
                    sector=entity.get("sector") or None,
                    description=entity.get("description") or None,
                )
            except Exception as e:
                errors.append(f"Could not create entity '{entity_name}': {e}")
                continue

        entity["entity_id"] = eid
        entity["in_crm"] = True
        entities_touched.add(eid)

        for cidx in chosen_idxs:
            person = contacts_at_entity[cidx] or {}
            try:
                db.upsert_contact_person(
                    entity_id=eid,
                    contact_name=person.get("contact_name") or "(unknown)",
                    contact_email=person.get("contact_email") or None,
                    contact_role=person.get("contact_role") or None,
                    contact_phone=person.get("contact_phone") or None,
                    research_group=person.get("research_group") or None,
                    linkedin_url=person.get("linkedin_url") or None,
                    project_name=person.get("project_name") or None,
                    source=person.get("source") or "unified_search",
                )
                contacts_added += 1
            except Exception as e:
                errors.append(
                    f"Could not add {person.get('contact_name') or 'contact'} "
                    f"to {entity_name}: {e}"
                )

    st.session_state["us_add_summary"] = {
        "contacts_added": contacts_added,
        "entities_touched": len(entities_touched),
        "errors": errors,
    }
    # clear checkbox state so the user isn't re-adding on next click. Using
    # pop() avoids any "widget already instantiated" weirdness on rerun.
    for eidx, contacts in enumerate(entity_contacts):
        for cidx in range(len(contacts)):
            st.session_state.pop(f"us_pick_{eidx}_{cidx}", None)
    st.rerun()


# ---------------------------------------------------------------------------
# CRM handoff panel (P4)
# ---------------------------------------------------------------------------


def _crm_handoff_panel(processed: list[dict], *, label_prefix: str = "") -> None:
    """
    After Live Pipeline finishes, give a clear handoff message + a one-click
    button that flips the sidebar to Pipeline & CRM. Counts unique entities
    and contacts as the message expects.
    """
    n_entities = len({(c.get("entity_name") or "").lower() for c in processed if c.get("entity_name")})
    n_contacts = sum(1 for c in processed if c.get("contact_name"))

    st.markdown("---")
    msg_prefix = f"**{label_prefix} complete.** " if label_prefix else ""
    st.success(
        f"{msg_prefix}{n_entities} entit{'y' if n_entities == 1 else 'ies'} and "
        f"{n_contacts} contact{'s' if n_contacts != 1 else ''} added to your "
        f"Entity Cards. Go to **Pipeline & CRM** to review and create leads."
    )
    if st.button(
        "→ Open Pipeline & CRM",
        key=f"goto_crm_{label_prefix.lower().replace(' ', '_')}",
        type="primary",
        use_container_width=True,
    ):
        st.session_state["nav_page"] = "Pipeline & CRM"
        st.rerun()


