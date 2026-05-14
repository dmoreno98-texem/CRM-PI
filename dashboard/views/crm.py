"""
Page 2 — Pipeline & CRM (v2 data model).

Three tabs:
  - 🏢 Entity Cards   — every entity we know, deduplicated, expandable into a
                        per-contact action list (Send Email · Create Lead).
  - 🎯 Active Leads   — only contacts that have been promoted to a lead.
                        Kanban + table + per-lead detail panel with full
                        action grid (Send / Call / Follow-up / etc.).
  - 📈 Analytics     — counts, funnel, distributions on the lead model.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from dashboard import actions, db
from dashboard.styling import (
    BG, BG_SECONDARY, BORDER, PRIMARY, PRIMARY_DARK, PRIMARY_SOFT,
    STAGE_COLORS, STAGE_LABELS, TIER_COLORS,
    flag_for, stage_badge, tier_badge,
)


# Editable dropdown options for the entity edit form.
EDIT_ENTITY_TYPES = [
    "", "University", "Research Center", "SME", "Company",
    "NGO", "Public Body", "Other",
]

EDIT_COUNTRY_OPTIONS = [
    "", "Spain", "Portugal", "Italy", "France", "Germany", "Austria",
    "Ireland", "United Kingdom", "Greece", "Latvia", "Netherlands",
    "Belgium", "Brussels", "Denmark", "Sweden", "Finland", "Poland",
    "Slovakia", "Hungary", "Czechia", "Romania", "Bulgaria",
    "Switzerland", "Estonia", "Lithuania", "Croatia", "Slovenia",
    "Cyprus", "Malta", "Luxembourg", "Turkey", "UK",
]

CONTACT_SOURCE_OPTIONS = [
    "", "Partner Excel", "Boss Excel", "Manual", "Apollo",
    "Unified Search", "Other",
]


def _select_with_freeform(label: str, options: list[str], current: str, key: str) -> str:
    """Selectbox that falls back to a text_input if `current` isn't in options."""
    cur = current or ""
    if cur in options:
        return st.selectbox(label, options, index=options.index(cur), key=key)
    return st.text_input(label, value=cur, key=key)


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------


def render() -> None:
    st.title("📊 Pipeline & CRM")
    st.caption("Two-level CRM: Entity Cards (every account we know) and Active Leads (in-pipeline opportunities).")

    db.init_db()

    # Top-level KPIs (entity-aware)
    es = db.entity_stats()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Entities", es["entities"])
    m2.metric("Contacts", es["contacts"])
    m3.metric("Active leads", es["leads"])
    m4.metric("Entities with leads", es["entities_with_leads"])

    if es["entities"] == 0:
        st.info(
            "No entities yet. Process an Excel in **Live Pipeline** or click "
            "**Bootstrap from artifacts** below to load existing data."
        )
        if st.button("🌱  Bootstrap from artifacts", type="primary"):
            n = db.bootstrap_from_artifacts(force=False)
            st.success(f"Inserted {n} legacy contacts; migration to v2 will run on next reload.")
            st.rerun()
        return

    tab_entities, tab_leads, tab_analytics = st.tabs([
        "🏢  Entity Cards",
        "🎯  Active Leads",
        "📈  Analytics",
    ])
    with tab_entities:
        _entity_cards_view()
    with tab_leads:
        _active_leads_view()
    with tab_analytics:
        _analytics_view()


# ---------------------------------------------------------------------------
# Tab 1 — Entity Cards
# ---------------------------------------------------------------------------


def _entity_cards_view() -> None:
    st.markdown("### Account-level view")
    st.caption(
        "Every entity we know about, deduplicated. Click an entity to see all "
        "contacts at that organization. Action buttons are PER PERSON: send "
        "an email or promote that contact to an active lead."
    )

    entities = db.get_all_entities()

    # Filters
    f1, f2, f3 = st.columns([2, 2, 2])
    with f1:
        name_q = st.text_input("Search by name", key="ent_name_q",
                                placeholder="e.g. CREDA, IRTA, university...")
    with f2:
        countries = sorted({e.get("country") for e in entities if e.get("country")})
        sel_country = st.multiselect("Country", countries, key="ent_country_q")
    with f3:
        types = sorted({e.get("entity_type") for e in entities if e.get("entity_type")})
        sel_type = st.multiselect("Type", types, key="ent_type_q") if types else []

    rows = list(entities)
    if name_q:
        q = name_q.lower().strip()
        rows = [
            e for e in rows
            if q in (e.get("entity_name") or "").lower()
            or q in (e.get("short_name") or "").lower()
        ]
    if sel_country:
        rows = [e for e in rows if e.get("country") in sel_country]
    if sel_type:
        rows = [e for e in rows if e.get("entity_type") in sel_type]

    st.caption(f"Showing **{len(rows)}** of {len(entities)} entities")
    st.markdown("---")

    for ent in rows:
        _render_entity_card(ent)


def _render_entity_card(entity: dict) -> None:
    eid = entity["entity_id"]
    contacts = db.get_contacts_for_entity(eid)
    lead_count = sum(
        1 for c in contacts if db.get_lead_for_contact(c["contact_id"])
    )
    flag = flag_for(entity.get("country"))

    head = (
        f"{flag}  **{entity['entity_name']}**"
        + (f"  ·  _{entity['short_name']}_" if entity.get("short_name") else "")
        + f"  ·  👥 {len(contacts)} contact{'s' if len(contacts) != 1 else ''}"
        + f"  ·  🎯 {lead_count} lead{'s' if lead_count != 1 else ''}"
    )

    with st.expander(head):
        edit_key = f"edit_entity_{eid}"
        if st.session_state.get(edit_key):
            _render_entity_edit_form(entity)
        else:
            _render_entity_info_block(entity)
        st.markdown("---")
        _render_contacts_section(entity, contacts)


def _render_entity_info_block(entity: dict) -> None:
    """Read-only entity info block with the full set of fields and an Edit button."""
    eid = entity["entity_id"]
    flag = flag_for(entity.get("country"))

    h1, h2, h3 = st.columns([5, 1.2, 1.4])
    with h1:
        st.markdown(f"#### {entity.get('entity_name') or '—'}")
    with h2:
        if st.button("✏️ Edit Entity", key=f"edit_entity_btn_{eid}",
                     use_container_width=True):
            st.session_state[f"edit_entity_{eid}"] = True
            st.rerun()
    with h3:
        if st.button("🗑️ Delete Entity", key=f"delete_entity_btn_{eid}",
                     use_container_width=True):
            st.session_state[f"confirm_delete_entity_{eid}"] = True
            st.rerun()

    if st.session_state.get(f"confirm_delete_entity_{eid}"):
        _render_delete_entity_confirm(entity)
        return

    # Two-column field grid — every field is shown, "—" when empty.
    rows = [
        ("Acronym",     entity.get("short_name") or "—"),
        ("PIC Number",  entity.get("pic_number") or "—"),
        ("Country",     f"{flag} {entity['country']}" if entity.get("country") else "—"),
        ("Entity Type", entity.get("entity_type") or "—"),
        ("Webpage",     _format_link(entity.get("website"))),
        ("Sector",      entity.get("sector") or "—"),
        ("VAT Number",  entity.get("vat_number") or "—"),
        ("Address",     entity.get("address") or "—"),
        ("City",        entity.get("city") or "—"),
        ("Postcode",    entity.get("postcode") or "—"),
        ("Projects",    _format_projects(entity)),
    ]
    for i in range(0, len(rows), 2):
        cols = st.columns(2)
        for j, (label, value) in enumerate(rows[i:i+2]):
            with cols[j]:
                st.markdown(
                    f"<div style='font-size:0.78rem;color:#666;text-transform:uppercase;"
                    f"letter-spacing:0.04em;'>{label}</div>"
                    f"<div style='font-size:0.95rem;color:#1a1a1a;margin-bottom:6px;'>{value}</div>",
                    unsafe_allow_html=True,
                )

    if entity.get("description"):
        st.caption(f"_{entity['description']}_")


def _format_link(url: str | None) -> str:
    if not url:
        return "—"
    href = url if url.startswith(("http://", "https://")) else f"https://{url}"
    return f"<a href='{href}' target='_blank' rel='noopener'>{url}</a>"


def _format_projects(entity: dict) -> str:
    """Return entity-level project list — combines explicit `projects` column
    with any project_name values found on its contacts."""
    explicit = entity.get("projects") or ""
    project_set: list[str] = []
    seen: set[str] = set()
    for blob in (explicit,):
        for tok in (t.strip() for t in str(blob).split(",")):
            if tok and tok.lower() not in seen:
                seen.add(tok.lower())
                project_set.append(tok)
    # also pull from contacts.project_name (covers data imported pre-projects-column)
    for c in db.get_contacts_for_entity(entity["entity_id"]):
        for tok in (t.strip() for t in str(c.get("project_name") or "").split(",")):
            if tok and tok.lower() not in seen:
                seen.add(tok.lower())
                project_set.append(tok)
    if not project_set:
        return "—"
    return ", ".join(f"<code>{p}</code>" for p in project_set)


def _render_entity_edit_form(entity: dict) -> None:
    eid = entity["entity_id"]
    with st.form(key=f"entity_edit_form_{eid}", clear_on_submit=False):
        st.markdown("#### Edit entity")
        c1, c2 = st.columns(2)
        with c1:
            name = st.text_input("Entity name",
                                 value=entity.get("entity_name") or "",
                                 key=f"ee_name_{eid}")
            acronym = st.text_input("Acronym",
                                    value=entity.get("short_name") or "",
                                    key=f"ee_acronym_{eid}")
            pic = st.text_input("PIC number",
                                value=entity.get("pic_number") or "",
                                key=f"ee_pic_{eid}")
            website = st.text_input("Webpage",
                                    value=entity.get("website") or "",
                                    key=f"ee_web_{eid}")
        with c2:
            country = _select_with_freeform(
                "Country", EDIT_COUNTRY_OPTIONS,
                entity.get("country") or "", key=f"ee_country_{eid}",
            )
            etype = _select_with_freeform(
                "Entity type", EDIT_ENTITY_TYPES,
                entity.get("entity_type") or "", key=f"ee_type_{eid}",
            )
            sector = st.text_input("Sector",
                                   value=entity.get("sector") or "",
                                   key=f"ee_sector_{eid}")
            projects = st.text_input(
                "Projects (comma-separated)",
                value=entity.get("projects") or "",
                key=f"ee_projects_{eid}",
            )
        st.markdown("##### Billing details")
        c3, c4 = st.columns(2)
        with c3:
            vat = st.text_input("VAT number",
                                value=entity.get("vat_number") or "",
                                key=f"ee_vat_{eid}")
            address = st.text_input("Address",
                                    value=entity.get("address") or "",
                                    key=f"ee_addr_{eid}")
        with c4:
            city = st.text_input("City",
                                 value=entity.get("city") or "",
                                 key=f"ee_city_{eid}")
            postcode = st.text_input("Postcode",
                                     value=entity.get("postcode") or "",
                                     key=f"ee_post_{eid}")
        description = st.text_area(
            "Description",
            value=entity.get("description") or "",
            key=f"ee_desc_{eid}", height=80,
        )
        notes = st.text_area(
            "Notes",
            value=entity.get("notes") or "",
            key=f"ee_notes_{eid}", height=70,
        )
        c_save, c_cancel = st.columns([1, 1])
        with c_save:
            saved = st.form_submit_button("💾 Save", type="primary", use_container_width=True)
        with c_cancel:
            cancelled = st.form_submit_button("❌ Cancel", use_container_width=True)

    if cancelled:
        st.session_state[f"edit_entity_{eid}"] = False
        st.rerun()
    if saved:
        if not name.strip():
            st.error("Entity name is required.")
            return
        db.update_entity_fields(
            eid,
            entity_name=name.strip(),
            short_name=acronym.strip(),
            pic_number=pic.strip(),
            website=website.strip(),
            country=country.strip(),
            entity_type=etype.strip(),
            sector=sector.strip(),
            projects=projects.strip(),
            vat_number=vat.strip(),
            address=address.strip(),
            city=city.strip(),
            postcode=postcode.strip(),
            description=description.strip(),
            notes=notes.strip(),
        )
        st.session_state[f"edit_entity_{eid}"] = False
        st.toast("Entity saved ✓")
        st.rerun()


def _render_contacts_section(entity: dict, contacts: list[dict]) -> None:
    eid = entity["entity_id"]
    st.markdown("##### 👥 Contacts")

    if not contacts:
        st.info(
            "No contacts at this entity yet. Click **➕ Add Contact** to add "
            "one manually, or run Apollo.io enrichment when available."
        )
    else:
        for person in contacts:
            _render_contact_row(entity, person)

    add_key = f"add_contact_{eid}"
    if st.session_state.get(add_key):
        _render_new_contact_form(entity)
    else:
        if st.button("➕ Add Contact", key=f"add_contact_btn_{eid}"):
            st.session_state[add_key] = True
            st.rerun()


def _render_contact_row(entity: dict, person: dict) -> None:
    cid = person["contact_id"]
    edit_key = f"edit_contact_{cid}"

    if st.session_state.get(edit_key):
        _render_contact_edit_form(entity, person)
        return

    lead = db.get_lead_for_contact(cid)

    with st.container(border=True):
        # Header line — name + role, then the lead badge if any
        head_l, head_r = st.columns([6, 1.4])
        with head_l:
            head = f"**{person.get('contact_name') or '—'}**"
            if person.get("contact_role"):
                head += f"  ·  _{person['contact_role']}_"
            st.markdown(head)
        with head_r:
            if lead:
                st.markdown(
                    stage_badge(lead.get("stage"), size="sm")
                    + " "
                    + tier_badge(lead.get("tier"), lead.get("tier_label"), size="sm"),
                    unsafe_allow_html=True,
                )

        # Field grid — every field shown, dash for unknowns
        grid = [
            ("Email",                person.get("contact_email") or "—"),
            ("Phone",                person.get("contact_phone") or "—"),
            ("Research Group",       person.get("research_group") or "—"),
            ("Projects",             person.get("project_name") or "—"),
            ("Source",               person.get("source") or "—"),
            ("LinkedIn",             _format_link(person.get("linkedin_url"))),
        ]
        for i in range(0, len(grid), 3):
            cols = st.columns(3)
            for j, (label, value) in enumerate(grid[i:i+3]):
                with cols[j]:
                    st.markdown(
                        f"<div style='font-size:0.72rem;color:#666;text-transform:uppercase;"
                        f"letter-spacing:0.04em;'>{label}</div>"
                        f"<div style='font-size:0.88rem;color:#1a1a1a;'>{value}</div>",
                        unsafe_allow_html=True,
                    )

        if person.get("notes"):
            st.caption(f"📝 {person['notes']}")

        # Action row
        b1, b2, b3, b4, _ = st.columns([1, 1, 1, 1, 1])
        with b1:
            email_label = "📧 View Email" if lead and lead.get("email_subject") else "📧 Draft Email"
            if st.button(email_label, key=f"act_email_{cid}", use_container_width=True):
                lead_id = _ensure_lead_for_contact(entity, person)
                if lead_id:
                    if not db.get_lead(lead_id).get("email_subject"):
                        with st.spinner("Drafting email..."):
                            actions.regenerate_email(lead_id)
                    st.session_state["selected_lead_id"] = lead_id
                    st.session_state["crm_active_tab"] = "leads"
                    st.toast("Opened in Active Leads")
                    st.rerun()
        with b2:
            if not lead:
                if st.button("🎯 Create Lead", key=f"act_lead_{cid}",
                             use_container_width=True, type="primary"):
                    with st.spinner(f"Running pipeline for {person['contact_name']}..."):
                        lead_id = _create_lead_full_pipeline(entity, person)
                    if lead_id:
                        st.session_state["selected_lead_id"] = lead_id
                        st.toast(f"Lead created — {person['contact_name']}")
                        st.rerun()
            else:
                if st.button("👁 Open Lead", key=f"act_open_lead_{cid}",
                             use_container_width=True):
                    st.session_state["selected_lead_id"] = lead["lead_id"]
                    st.rerun()
        with b3:
            if st.button("✏️ Edit", key=f"edit_contact_btn_{cid}",
                         use_container_width=True):
                st.session_state[edit_key] = True
                st.rerun()
        with b4:
            if st.button("🗑️ Delete", key=f"delete_contact_btn_{cid}",
                         use_container_width=True):
                st.session_state[f"confirm_delete_contact_{cid}"] = True
                st.rerun()

        if st.session_state.get(f"confirm_delete_contact_{cid}"):
            _render_delete_contact_confirm(entity, person)


def _render_contact_edit_form(entity: dict, person: dict) -> None:
    cid = person["contact_id"]
    with st.container(border=True), st.form(
        key=f"contact_edit_form_{cid}", clear_on_submit=False,
    ):
        st.markdown(f"##### ✏️ Editing **{person.get('contact_name') or 'contact'}**")
        c1, c2, c3 = st.columns(3)
        with c1:
            name = st.text_input("Contact name",
                                 value=person.get("contact_name") or "",
                                 key=f"ec_name_{cid}")
            email = st.text_input("Email",
                                  value=person.get("contact_email") or "",
                                  key=f"ec_email_{cid}")
        with c2:
            role = st.text_input("Role / Position",
                                 value=person.get("contact_role") or "",
                                 key=f"ec_role_{cid}")
            phone = st.text_input("Phone",
                                  value=person.get("contact_phone") or "",
                                  key=f"ec_phone_{cid}")
        with c3:
            research_group = st.text_input(
                "Research Group / Department",
                value=person.get("research_group") or "",
                key=f"ec_rg_{cid}",
            )
            project_name = st.text_input(
                "Projects (comma-separated)",
                value=person.get("project_name") or "",
                key=f"ec_proj_{cid}",
            )
        c4, c5 = st.columns(2)
        with c4:
            source = _select_with_freeform(
                "Source", CONTACT_SOURCE_OPTIONS,
                person.get("source") or "", key=f"ec_source_{cid}",
            )
        with c5:
            linkedin = st.text_input(
                "LinkedIn URL",
                value=person.get("linkedin_url") or "",
                key=f"ec_linkedin_{cid}",
            )
        notes = st.text_area("Notes",
                             value=person.get("notes") or "",
                             key=f"ec_notes_{cid}", height=70)
        sa, sb = st.columns(2)
        with sa:
            saved = st.form_submit_button("💾 Save", type="primary", use_container_width=True)
        with sb:
            cancelled = st.form_submit_button("❌ Cancel", use_container_width=True)

    if cancelled:
        st.session_state[f"edit_contact_{cid}"] = False
        st.rerun()
    if saved:
        if not name.strip():
            st.error("Contact name is required.")
            return
        db.update_contact_fields(
            cid,
            contact_name=name.strip(),
            contact_email=email.strip(),
            contact_role=role.strip(),
            contact_phone=phone.strip(),
            research_group=research_group.strip(),
            project_name=project_name.strip(),
            source=source.strip(),
            linkedin_url=linkedin.strip(),
            notes=notes.strip(),
        )
        st.session_state[f"edit_contact_{cid}"] = False
        st.toast("Contact saved ✓")
        st.rerun()


def _render_delete_contact_confirm(entity: dict, person: dict) -> None:
    cid = person["contact_id"]
    confirm_key = f"confirm_delete_contact_{cid}"
    with st.container(border=True):
        st.warning(
            f"Delete **{person.get('contact_name') or 'this contact'}** "
            f"from **{entity.get('entity_name') or 'this entity'}**? "
            "This cannot be undone."
        )
        c1, c2, _ = st.columns([1, 1, 4])
        with c1:
            if st.button("🗑️ Confirm delete", key=f"confirm_del_contact_yes_{cid}",
                         type="primary", use_container_width=True):
                db.delete_contact(cid)
                st.session_state.pop(confirm_key, None)
                st.toast(f"Deleted {person.get('contact_name') or 'contact'} ✓")
                st.rerun()
        with c2:
            if st.button("Cancel", key=f"confirm_del_contact_no_{cid}",
                         use_container_width=True):
                st.session_state.pop(confirm_key, None)
                st.rerun()


def _render_delete_entity_confirm(entity: dict) -> None:
    eid = entity["entity_id"]
    confirm_key = f"confirm_delete_entity_{eid}"
    contact_count = len(db.get_contacts_for_entity(eid))
    with st.container(border=True):
        msg = (
            f"Delete **{entity.get('entity_name') or 'this entity'}** "
            f"and all its contacts? This cannot be undone."
        )
        if contact_count:
            msg += f"  \n_{contact_count} contact{'s' if contact_count != 1 else ''} will also be removed._"
        st.warning(msg)
        c1, c2, _ = st.columns([1.4, 1, 4])
        with c1:
            if st.button("🗑️ Confirm delete entity", key=f"confirm_del_entity_yes_{eid}",
                         type="primary", use_container_width=True):
                name = entity.get("entity_name") or "entity"
                db.delete_entity(eid)
                st.session_state.pop(confirm_key, None)
                st.toast(f"Deleted {name} ✓")
                st.rerun()
        with c2:
            if st.button("Cancel", key=f"confirm_del_entity_no_{eid}",
                         use_container_width=True):
                st.session_state.pop(confirm_key, None)
                st.rerun()


def _render_new_contact_form(entity: dict) -> None:
    eid = entity["entity_id"]
    with st.container(border=True), st.form(
        key=f"new_contact_form_{eid}", clear_on_submit=True,
    ):
        st.markdown(f"##### ➕ New contact at **{entity.get('entity_name') or 'this entity'}**")
        c1, c2, c3 = st.columns(3)
        with c1:
            name = st.text_input("Contact name *", key=f"nc_name_{eid}")
            email = st.text_input("Email", key=f"nc_email_{eid}")
        with c2:
            role = st.text_input("Role / Position", key=f"nc_role_{eid}")
            phone = st.text_input("Phone", key=f"nc_phone_{eid}")
        with c3:
            research_group = st.text_input("Research Group / Department",
                                           key=f"nc_rg_{eid}")
            project_name = st.text_input("Projects (comma-separated)",
                                         key=f"nc_proj_{eid}")
        c4, c5 = st.columns(2)
        with c4:
            source = st.selectbox(
                "Source", CONTACT_SOURCE_OPTIONS,
                index=CONTACT_SOURCE_OPTIONS.index("Manual"),
                key=f"nc_source_{eid}",
            )
        with c5:
            linkedin = st.text_input("LinkedIn URL", key=f"nc_linkedin_{eid}")
        notes = st.text_area("Notes", height=70, key=f"nc_notes_{eid}")
        sa, sb = st.columns(2)
        with sa:
            saved = st.form_submit_button("💾 Save", type="primary", use_container_width=True)
        with sb:
            cancelled = st.form_submit_button("❌ Cancel", use_container_width=True)

    if cancelled:
        st.session_state[f"add_contact_{eid}"] = False
        st.rerun()
    if saved:
        if not name.strip():
            st.error("Contact name is required.")
            return
        db.upsert_contact_person(
            entity_id=eid,
            contact_name=name.strip(),
            contact_email=email.strip() or None,
            contact_role=role.strip() or None,
            contact_phone=phone.strip() or None,
            research_group=research_group.strip() or None,
            linkedin_url=linkedin.strip() or None,
            project_name=project_name.strip() or None,
            source=source or "Manual",
            notes=notes.strip() or None,
        )
        st.session_state[f"add_contact_{eid}"] = False
        st.toast(f"Added {name.strip()} ✓")
        st.rerun()


def _ensure_lead_for_contact(entity: dict, person: dict) -> str | None:
    """If a lead already exists, return it. Otherwise run the full pipeline."""
    existing = db.get_lead_for_contact(person["contact_id"])
    if existing:
        return existing["lead_id"]
    return _create_lead_full_pipeline(entity, person)


def _create_lead_full_pipeline(entity: dict, person: dict) -> str | None:
    """
    Promote a contact to a lead by running classify → trojan horse → email.
    Persists everything to the leads table.
    """
    from agents import classifier, messenger, trojan_horse

    # Reconstruct the rich dict the agents expect
    raw = {
        "id": f"LEAD_{person['contact_id']}",
        "entity_name": entity["entity_name"],
        "short_name": entity.get("short_name"),
        "country": entity.get("country"),
        "contact_name": person["contact_name"],
        "contact_email": person.get("contact_email"),
        "contact_role": person.get("contact_role"),
        "project": person.get("project_name"),
        "source": person.get("source") or "manual",
    }
    extra = person.get("extra") or {}
    raw.update({k: extra[k] for k in (
        "their_role", "our_role", "relationship_quality", "is_proposal_only",
    ) if k in extra})

    try:
        classified = classifier.classify_contact(raw)
        with_inputs = trojan_horse.generate_trojan_horse(classified)
        with_email = messenger.draft_email(with_inputs)
    except Exception as e:
        st.error(f"Pipeline failed: {e}")
        return None

    lead_id = db.create_lead(
        contact_id=person["contact_id"],
        entity_id=entity["entity_id"],
        stage="IDENTIFIED",
        priority_score=classified.get("priority_score"),
        tier=classified.get("tier"),
        tier_label=classified.get("tier_label"),
        trojan_horse=with_inputs.get("trojan_horse"),
        pain_point=with_inputs.get("pain_point"),
        email_subject=with_email.get("email_subject"),
        email_body=with_email.get("email_body"),
        email_language=with_email.get("email_language"),
        extra={k: v for k, v in with_inputs.items() if k in (
            "company", "niche", "concrete_benefit", "social_proof",
            "contact_excuse", "cta_schedule",
        )},
    )
    db.add_interaction(
        lead_id=lead_id,
        action_type="lead_created",
        channel="internal",
        content=f"Promoted {person['contact_name']} to lead",
        notes=f"Tier {classified.get('tier')} — {classified.get('tier_label')}",
    )
    return lead_id


# ---------------------------------------------------------------------------
# Tab 2 — Active Leads
# ---------------------------------------------------------------------------


def _active_leads_view() -> None:
    leads = db.get_leads_with_join()
    if not leads:
        st.info(
            "No active leads yet. Go to **Entity Cards**, find a contact you "
            "want to pitch, and click **🎯 Create Lead**."
        )
        return

    if st.session_state.get("selected_lead_id"):
        _lead_detail_panel(st.session_state["selected_lead_id"])
        st.markdown("---")

    sub_kanban, sub_table = st.tabs(["🗂  Kanban Board", "📋  Table View"])
    with sub_kanban:
        _leads_kanban(leads)
    with sub_table:
        _leads_table(leads)


KANBAN_COLUMNS = [
    "IDENTIFIED", "OUTREACH_SENT", "RESPONDED",
    "QUALIFYING", "MEETING_SCHEDULED", "PROPOSAL_SENT",
]


def _leads_kanban(leads: list[dict]) -> None:
    by_stage: dict[str, list[dict]] = {s: [] for s in db.PIPELINE_STAGES}
    for l in leads:
        stage = l.get("stage") or "IDENTIFIED"
        by_stage.setdefault(stage, []).append(l)

    cols = st.columns(len(KANBAN_COLUMNS))
    for col, stage in zip(cols, KANBAN_COLUMNS):
        with col:
            st.markdown(
                f"<div style='text-align:center;'>"
                f"{stage_badge(stage, size='sm')}<br/>"
                f"<span style='font-size:0.85rem;color:#666;'>"
                f"{len(by_stage.get(stage, []))} leads</span></div>",
                unsafe_allow_html=True,
            )
            st.write("")
            for l in by_stage.get(stage, [])[:50]:
                _kanban_card(l)

    for stage in ("CLOSED_WON", "CLOSED_LOST", "NURTURE"):
        rows = by_stage.get(stage, [])
        if not rows:
            continue
        with st.expander(f"{STAGE_LABELS[stage]} ({len(rows)})"):
            for l in rows:
                _kanban_card(l)


def _kanban_card(lead: dict) -> None:
    lid = lead["lead_id"]
    flag = flag_for(lead.get("country"))
    entity = lead.get("entity_name") or "?"
    name = lead.get("contact_name") or "(no contact)"
    days = db.days_in_stage(lead)
    age_text = "today" if days == 0 else (f"{days}d ago")

    with st.container(border=True):
        st.markdown(
            f"<div style='font-size:0.92rem;font-weight:600;color:#1a1a1a;margin-bottom:2px;'>"
            f"{flag} {entity}</div>"
            f"<div style='font-size:0.82rem;color:#666;margin-bottom:6px;'>{name}</div>",
            unsafe_allow_html=True,
        )
        bc1, bc2 = st.columns([3, 2])
        with bc1:
            st.markdown(
                tier_badge(lead.get("tier"), lead.get("tier_label"), size="sm"),
                unsafe_allow_html=True,
            )
        with bc2:
            st.markdown(
                f"<div style='font-size:0.7rem;color:#999;text-align:right;'>{age_text}</div>",
                unsafe_allow_html=True,
            )
        if st.button("Open", key=f"open_lead_{lid}", use_container_width=True):
            st.session_state["selected_lead_id"] = lid
            st.rerun()


def _leads_table(leads: list[dict]) -> None:
    f1, f2, f3 = st.columns(3)
    with f1:
        sel_stage = st.multiselect(
            "Stage", db.PIPELINE_STAGES,
            format_func=lambda s: STAGE_LABELS.get(s, s),
            key="lead_tbl_stage",
        )
    with f2:
        sel_tier = st.multiselect("Tier", [1, 2, 3, 4], key="lead_tbl_tier")
    with f3:
        countries = sorted({l.get("country") for l in leads if l.get("country")})
        sel_country = st.multiselect("Country", countries, key="lead_tbl_country")

    rows = list(leads)
    if sel_stage:
        rows = [l for l in rows if l.get("stage") in sel_stage]
    if sel_tier:
        rows = [l for l in rows if l.get("tier") in sel_tier]
    if sel_country:
        rows = [l for l in rows if l.get("country") in sel_country]

    st.caption(f"{len(rows)} leads after filters")

    for l in rows:
        lid = l["lead_id"]
        flag = flag_for(l.get("country"))
        head = (
            f"{flag}  **{l.get('entity_name','?')}**  ·  "
            f"{l.get('contact_name') or '(no contact)'}  ·  "
            f"T{l.get('tier','?')}  ·  Pri {l.get('priority_score','?')}  ·  "
            f"_{STAGE_LABELS.get(l.get('stage','IDENTIFIED'), l.get('stage'))}_"
        )
        with st.expander(head):
            cc1, cc2 = st.columns([1, 2])
            with cc1:
                st.markdown(stage_badge(l.get("stage"), size="sm"), unsafe_allow_html=True)
                st.markdown(tier_badge(l.get("tier"), l.get("tier_label"), size="sm"), unsafe_allow_html=True)
                if l.get("contact_email"):
                    st.write(f"📧 {l['contact_email']}")
                if l.get("project_name"):
                    st.write(f"📋 {l['project_name']}")
                if l.get("email_language"):
                    st.write(f"🗣 {l['email_language']}")
                if st.button("Open detail", key=f"lead_tbl_open_{lid}"):
                    st.session_state["selected_lead_id"] = lid
                    st.rerun()
            with cc2:
                if l.get("trojan_horse"):
                    st.markdown(f"**🎯 Trojan Horse:** {l['trojan_horse']}")
                if l.get("email_subject"):
                    st.markdown(f"**Subject:** {l['email_subject']}")
                    st.code(l.get("email_body", ""), language=None)


# ---------------------------------------------------------------------------
# Lead detail panel (full action grid + email editor)
# ---------------------------------------------------------------------------


def _lead_detail_panel(lead_id: str) -> None:
    lead = db.get_lead(lead_id)
    if not lead:
        st.warning(f"Lead `{lead_id}` not found.")
        if st.button("← Back to leads"):
            st.session_state.pop("selected_lead_id", None)
            st.rerun()
        return

    contact = db.get_contact_person(lead["contact_id"]) or {}
    entity = db.get_entity(lead["entity_id"]) or {}

    flag = flag_for(entity.get("country"))
    h1, h2 = st.columns([6, 1])
    with h1:
        st.markdown(
            f"### {flag} {entity.get('entity_name','?')} — "
            f"{contact.get('contact_name') or '(no contact)'}"
        )
        sub_parts = []
        if contact.get("contact_email"):
            sub_parts.append(f"📧 {contact['contact_email']}")
        if contact.get("project_name"):
            sub_parts.append(f"📋 {contact['project_name']}")
        if lead.get("email_language"):
            sub_parts.append(f"🗣 {lead['email_language']}")
        if sub_parts:
            st.caption(" · ".join(sub_parts))
        st.markdown(
            tier_badge(lead.get("tier"), lead.get("tier_label"), size="sm")
            + "  " + stage_badge(lead.get("stage"), size="sm"),
            unsafe_allow_html=True,
        )
    with h2:
        if st.button("✕ Close", key="lead_detail_close", use_container_width=True):
            st.session_state.pop("selected_lead_id", None)
            st.rerun()

    st.markdown("#### Actions")
    cur_stage = lead.get("stage") or "IDENTIFIED"
    a1, a2, a3, a4, a5 = st.columns(5)
    with a1:
        if st.button("📧  Send Email", key="act_send", use_container_width=True,
                     disabled=cur_stage not in ("IDENTIFIED",)):
            actions.mark_outreach_sent(lead_id)
            st.toast("Logged as Outreach Sent")
            st.rerun()
    with a2:
        if st.button("📞  Generate Call Script", key="act_call", use_container_width=True):
            script_key = f"call_script_data_{lead_id}"
            if script_key not in st.session_state:
                with st.spinner("Generating call script..."):
                    st.session_state[script_key] = actions.generate_call_script(lead_id)
            st.session_state["show_form_call_script"] = True
            st.rerun()
    with a3:
        if st.button("↩️  Follow-up", key="act_follow", use_container_width=True):
            with st.spinner("Drafting a follow-up email..."):
                actions.regenerate_followup(lead_id)
            st.toast("Follow-up email drafted")
            st.rerun()
    with a4:
        if st.button("🔄  New Angle", key="act_offer", use_container_width=True,
                     help="Regenerate the Trojan Horse with a different angle and redraft the email."):
            with st.spinner("Generating fresh angle..."):
                actions.regenerate_offer(lead_id)
            st.toast("New Trojan Horse + email ready")
            st.rerun()
    with a5:
        if st.button("📋  Create Offer", key="act_prop", use_container_width=True):
            st.session_state["show_form_offer"] = not st.session_state.get("show_form_offer", False)
            st.session_state.pop(f"offer_step_{lead_id}", None)
            st.rerun()

    a6, a7, a8, a9, a10 = st.columns(5)
    with a6:
        if st.button("📅  Meeting", key="act_meet", use_container_width=True):
            st.session_state["show_form_meeting"] = not st.session_state.get("show_form_meeting", False)
    with a7:
        if st.button("⏸️  Nurture", key="act_nurture", use_container_width=True):
            st.session_state["show_form_nurture"] = not st.session_state.get("show_form_nurture", False)
    with a8:
        if st.button("✅  Won", key="act_won", use_container_width=True):
            st.session_state["show_form_won"] = not st.session_state.get("show_form_won", False)
    with a9:
        if st.button("❌  Lost", key="act_lost", use_container_width=True):
            st.session_state["show_form_lost"] = not st.session_state.get("show_form_lost", False)
    with a10:
        if st.button("📝  Note", key="act_note", use_container_width=True):
            st.session_state["show_form_note"] = not st.session_state.get("show_form_note", False)

    _render_call_script_panel(lead_id)
    _render_offer_form(lead_id, lead)
    _render_action_forms(lead_id)
    _render_email_editor(lead_id, lead)
    _render_offers_section(lead_id)

    st.markdown("#### Interaction history")
    interactions = db.get_interactions(lead_id)
    if not interactions:
        st.caption("_no actions logged yet_")
    else:
        for it in interactions:
            icon = _icon_for_action(it.get("action_type", ""))
            ts = it.get("timestamp", "")
            channel = it.get("channel", "")
            content = it.get("content", "")
            notes = it.get("notes", "")
            with st.container(border=True):
                st.markdown(
                    f"**{icon} {it.get('action_type','?')}**  "
                    f"<span style='color:#999;font-size:0.8rem;'>· {channel} · {ts}</span>",
                    unsafe_allow_html=True,
                )
                if content:
                    st.write(content)
                if notes and notes != content:
                    st.caption(notes)


def _icon_for_action(action_type: str) -> str:
    mapping = {
        "email_sent": "📧", "call_logged": "📞",
        "followup_drafted": "↩️", "offer_regenerated": "🔄",
        "email_regenerated": "✨", "email_edited": "📝",
        "proposal_sent": "📋", "meeting_scheduled": "📅",
        "nurture": "⏸️", "closed_won": "✅", "closed_lost": "❌",
        "note": "📝", "response_received": "💬",
        "lead_created": "🎯",
    }
    return mapping.get(action_type, "•")


def _render_email_editor(lead_id: str, lead: dict) -> None:
    """Edit toggle + Save / Regenerate / Generate Follow-up."""
    st.markdown("#### Current outreach email")
    if lead.get("trojan_horse"):
        st.info(f"🎯 **Trojan Horse:** {lead['trojan_horse']}")

    if not lead.get("email_subject") and not lead.get("email_body"):
        st.caption("_no email drafted yet_")
        if st.button("✨ Draft initial email", key=f"email_draft_{lead_id}", type="primary"):
            with st.spinner("Drafting email..."):
                actions.regenerate_email(lead_id)
            st.rerun()
        return

    edit_key = f"email_edit_mode_{lead_id}"
    edit_mode = st.session_state.get(edit_key, False)

    tb1, tb2, tb3, _ = st.columns([1, 1.2, 1.2, 4])
    with tb1:
        toggle_label = "✕ Cancel edit" if edit_mode else "✏️ Edit"
        if st.button(toggle_label, key=f"email_toggle_{lead_id}", use_container_width=True):
            st.session_state[edit_key] = not edit_mode
            st.rerun()
    with tb2:
        if st.button(
            "✨ Regenerate Email",
            key=f"email_regen_{lead_id}",
            use_container_width=True,
            help="Re-run the Messenger agent with the current Trojan Horse — produces a fresh wording.",
        ):
            with st.spinner("Re-drafting email..."):
                actions.regenerate_email(lead_id)
            st.toast("Email regenerated ✓")
            st.rerun()
    with tb3:
        if st.button(
            "↩️ Generate Follow-up",
            key=f"email_followup_{lead_id}",
            use_container_width=True,
            help="Draft a NEW follow-up with a different angle than the original.",
        ):
            with st.spinner("Drafting follow-up..."):
                actions.generate_followup(lead_id)
            st.toast("Follow-up email drafted ✓")
            st.rerun()

    if edit_mode:
        subj_key = f"email_subject_edit_{lead_id}"
        body_key = f"email_body_edit_{lead_id}"
        edited_subject = st.text_input(
            "Subject",
            value=st.session_state.get(subj_key, lead.get("email_subject", "")),
            key=subj_key,
        )
        edited_body = st.text_area(
            "Body",
            value=st.session_state.get(body_key, lead.get("email_body", "")),
            key=body_key,
            height=380,
        )
        save_col, info_col = st.columns([1, 4])
        with save_col:
            if st.button("💾 Save Changes", key=f"email_save_{lead_id}", type="primary",
                         use_container_width=True):
                actions.save_email_edit(lead_id, subject=edited_subject, body=edited_body)
                st.session_state[edit_key] = False
                st.toast("Email saved ✓")
                st.rerun()
        with info_col:
            wc = len(edited_body.split())
            st.caption(
                f"📏 {wc} words · target 150–200 · "
                f"language: {lead.get('email_language','?')}"
            )
    else:
        st.markdown(f"**Subject:** {lead.get('email_subject','')}")
        st.code(lead.get("email_body", ""), language=None)


def _render_call_script_panel(lead_id: str) -> None:
    """Editable call + voicemail script with Call / AI Call sub-actions."""
    if not st.session_state.get("show_form_call_script"):
        return
    script_key = f"call_script_data_{lead_id}"
    data = st.session_state.get(script_key) or {}
    call_text_key = f"call_script_text_{lead_id}"
    vm_text_key = f"voicemail_text_{lead_id}"

    with st.container(border=True):
        st.markdown("#### 📞 Call Script")
        st.caption(
            f"Language: **{data.get('language','EN')}** · "
            "edit freely before placing the call."
        )
        edited_call = st.text_area(
            "Call script (4-phase, ~30 seconds)",
            value=st.session_state.get(call_text_key, data.get("call_script", "")),
            key=call_text_key,
            height=260,
        )
        edited_vm = st.text_area(
            "Voicemail script (~20 seconds)",
            value=st.session_state.get(vm_text_key, data.get("voicemail_script", "")),
            key=vm_text_key,
            height=120,
        )

        c1, c2, c3, c4 = st.columns([1, 1, 1, 2])
        with c1:
            if st.button("📞 Call", key=f"call_manual_{lead_id}",
                         type="primary", use_container_width=True):
                st.session_state[f"show_call_outcome_{lead_id}"] = True
                st.rerun()
        with c2:
            if st.button("🤖 AI Call", key=f"call_ai_{lead_id}",
                         use_container_width=True):
                actions.log_ai_call(lead_id, notes="Triggered from CRM call panel")
                st.info(
                    "AI calling integration coming in Phase 2 — for now, "
                    "use the script above for manual calls."
                )
                st.session_state.pop("show_form_call_script", None)
                st.session_state.pop(script_key, None)
                st.toast("AI call queued (Phase-2 placeholder) — stage moved to Outreach Sent")
                st.rerun()
        with c3:
            if st.button("🔄 Regenerate", key=f"call_regen_{lead_id}",
                         use_container_width=True):
                with st.spinner("Regenerating call script..."):
                    st.session_state[script_key] = actions.generate_call_script(lead_id)
                st.session_state.pop(call_text_key, None)
                st.session_state.pop(vm_text_key, None)
                st.rerun()
        with c4:
            if st.button("✕ Close", key=f"call_close_{lead_id}",
                         use_container_width=True):
                st.session_state.pop("show_form_call_script", None)
                st.session_state.pop(script_key, None)
                st.rerun()

        if st.session_state.get(f"show_call_outcome_{lead_id}"):
            with st.form(key=f"form_manual_call_{lead_id}", clear_on_submit=True):
                st.markdown("**Log manual call outcome**")
                outcome = st.selectbox("Outcome", ["answered", "no_answer", "voicemail"])
                notes = st.text_area("Notes", height=80)
                cc1, cc2 = st.columns(2)
                with cc1:
                    submit = st.form_submit_button("Log call", type="primary")
                with cc2:
                    cancel = st.form_submit_button("Cancel")
            if submit:
                actions.log_manual_call(lead_id, outcome=outcome, notes=notes)
                st.session_state.pop(f"show_call_outcome_{lead_id}", None)
                st.session_state.pop("show_form_call_script", None)
                st.session_state.pop(script_key, None)
                st.toast("Call logged ✓ — stage moved to Outreach Sent")
                st.rerun()
            if cancel:
                st.session_state.pop(f"show_call_outcome_{lead_id}", None)
                st.rerun()


def _render_offer_form(lead_id: str, lead: dict) -> None:
    """Two-step Create Offer form: service type → details → save."""
    if not st.session_state.get("show_form_offer"):
        return

    contact = db.get_contact_person(lead["contact_id"]) or {}
    entity = db.get_entity(lead["entity_id"]) or {}
    step_key = f"offer_step_{lead_id}"

    with st.container(border=True):
        st.markdown("#### 📋 Create Offer")

        # ---- Step 1 — Service type ------------------------------------
        if st.session_state.get(step_key, "service") == "service":
            st.markdown("**Step 1 — Select service type**")
            choice = st.radio(
                "Service",
                [actions.SERVICE_TYPE_PM_ES, actions.SERVICE_TYPE_PROPOSAL_ES],
                key=f"offer_service_type_{lead_id}",
            )
            cc1, cc2, _ = st.columns([1, 1, 4])
            with cc1:
                if st.button("Next →", key=f"offer_next_{lead_id}", type="primary",
                             use_container_width=True):
                    st.session_state[f"offer_chosen_service_{lead_id}"] = choice
                    st.session_state[step_key] = "details"
                    st.rerun()
            with cc2:
                if st.button("Cancel", key=f"offer_cancel1_{lead_id}",
                             use_container_width=True):
                    st.session_state.pop("show_form_offer", None)
                    st.session_state.pop(step_key, None)
                    st.rerun()
            return

        # ---- Step 2 — Details form ------------------------------------
        service_type = st.session_state.get(
            f"offer_chosen_service_{lead_id}", actions.SERVICE_TYPE_PM_ES,
        )
        st.markdown(f"**Step 2 — Offer details**  ·  _{service_type}_")

        prefill_offer_number = db.next_offer_number(
            db._offer_programme_token(contact.get("project_name") or ""),
        )
        with st.form(key=f"form_offer_{lead_id}", clear_on_submit=False):
            r1c1, r1c2 = st.columns(2)
            with r1c1:
                offer_number = st.text_input(
                    "Offer number", value=prefill_offer_number,
                    key=f"of_num_{lead_id}",
                )
            with r1c2:
                offer_date = st.date_input(
                    "Date", value=date.today(), key=f"of_date_{lead_id}",
                )

            st.markdown("##### Client")
            c1c1, c1c2 = st.columns(2)
            with c1c1:
                client_name = st.text_input(
                    "Client name", value=entity.get("entity_name", ""),
                    key=f"of_client_{lead_id}",
                )
                vat = st.text_input(
                    "VAT number", value=entity.get("vat_number") or "",
                    key=f"of_vat_{lead_id}",
                )
                addr = st.text_input(
                    "Address", value=entity.get("address") or "",
                    key=f"of_addr_{lead_id}",
                )
                city = st.text_input(
                    "City", value=entity.get("city") or "",
                    key=f"of_city_{lead_id}",
                )
            with c1c2:
                country = st.text_input(
                    "Country", value=entity.get("country") or "",
                    key=f"of_country_{lead_id}",
                )
                postcode = st.text_input(
                    "Postcode", value=entity.get("postcode") or "",
                    key=f"of_post_{lead_id}",
                )
                phone = st.text_input(
                    "Phone", value=contact.get("contact_phone") or "",
                    key=f"of_phone_{lead_id}",
                )
                email = st.text_input(
                    "Email", value=contact.get("contact_email") or "",
                    key=f"of_email_{lead_id}",
                )

            st.markdown("##### Project")
            project_ref = st.text_input(
                "Project reference (e.g. 'LIFE-2025-SAP-ENV - CIRCORK')",
                value=contact.get("project_name") or "",
                key=f"of_pref_{lead_id}",
            )
            services = st.text_area(
                "Services offered",
                value=actions.default_services_text(service_type),
                key=f"of_services_{lead_id}",
                height=180,
            )

            sa, sb, sc = st.columns([1, 1, 4])
            with sa:
                save = st.form_submit_button("💾 Save Offer", type="primary",
                                              use_container_width=True)
            with sb:
                cancel = st.form_submit_button("Cancel", use_container_width=True)
            with sc:
                back = st.form_submit_button("← Back", use_container_width=True)

        if save:
            offer_id = actions.create_offer_for_lead(
                lead_id,
                service_type=service_type,
                offer_number=offer_number.strip() or prefill_offer_number,
                date=offer_date.isoformat(),
                client_name=client_name.strip(),
                vat_number=vat.strip(),
                address=addr.strip(),
                city=city.strip(),
                country=country.strip(),
                postcode=postcode.strip(),
                phone=phone.strip(),
                email=email.strip(),
                project_reference=project_ref.strip(),
                services_description=services,
            )
            if offer_id:
                # Persist VAT/address/city/postcode back onto the entity so the
                # next offer at this organisation pre-fills them automatically.
                db.update_entity_fields(
                    entity["entity_id"],
                    vat_number=vat.strip(),
                    address=addr.strip(),
                    city=city.strip(),
                    postcode=postcode.strip(),
                )
                st.session_state.pop("show_form_offer", None)
                st.session_state.pop(step_key, None)
                st.session_state.pop(f"offer_chosen_service_{lead_id}", None)
                st.toast(
                    f"Offer created for {client_name or entity.get('entity_name')}. "
                    "View and edit it from the lead detail panel."
                )
                st.rerun()
            else:
                st.error("Failed to create offer — lead not found.")
        if back:
            st.session_state[step_key] = "service"
            st.rerun()
        if cancel:
            st.session_state.pop("show_form_offer", None)
            st.session_state.pop(step_key, None)
            st.session_state.pop(f"offer_chosen_service_{lead_id}", None)
            st.rerun()


def _render_offers_section(lead_id: str) -> None:
    offers = db.get_offers_for_lead(lead_id)
    if not offers:
        return
    st.markdown(f"#### 📋 Offers ({len(offers)})")
    for off in offers:
        head = (
            f"`{off.get('offer_number','?')}`  ·  "
            f"{off.get('date','')}  ·  "
            f"{off.get('service_type','')}  ·  "
            f"{off.get('project_reference') or '—'}  ·  "
            f"_{off.get('status','DRAFT')}_"
        )
        with st.expander(head):
            edit_key = f"edit_offer_{off['offer_id']}"
            if st.session_state.get(edit_key):
                _render_offer_edit_form(off)
            else:
                _render_offer_view(off)


def _render_offer_view(off: dict) -> None:
    grid = [
        ("Offer #",          off.get("offer_number") or "—"),
        ("Date",             off.get("date") or "—"),
        ("Service",          off.get("service_type") or "—"),
        ("Project ref",      off.get("project_reference") or "—"),
        ("Client",           off.get("client_name") or "—"),
        ("VAT",              off.get("vat_number") or "—"),
        ("Address",          off.get("address") or "—"),
        ("City",             off.get("city") or "—"),
        ("Country",          off.get("country") or "—"),
        ("Postcode",         off.get("postcode") or "—"),
        ("Phone",            off.get("phone") or "—"),
        ("Email",            off.get("email") or "—"),
    ]
    for i in range(0, len(grid), 3):
        cols = st.columns(3)
        for j, (label, value) in enumerate(grid[i:i+3]):
            with cols[j]:
                st.markdown(
                    f"<div style='font-size:0.72rem;color:#666;text-transform:uppercase;"
                    f"letter-spacing:0.04em;'>{label}</div>"
                    f"<div style='font-size:0.88rem;color:#1a1a1a;'>{value}</div>",
                    unsafe_allow_html=True,
                )
    if off.get("services_description"):
        st.caption("Services description")
        st.code(off["services_description"], language=None)
    eb1, _ = st.columns([1, 5])
    with eb1:
        if st.button("✏️ Edit", key=f"edit_offer_btn_{off['offer_id']}",
                     use_container_width=True):
            st.session_state[f"edit_offer_{off['offer_id']}"] = True
            st.rerun()


def _render_offer_edit_form(off: dict) -> None:
    oid = off["offer_id"]
    with st.form(key=f"offer_edit_form_{oid}", clear_on_submit=False):
        c1, c2 = st.columns(2)
        with c1:
            offer_number = st.text_input("Offer number", value=off.get("offer_number") or "")
            offer_date = st.text_input("Date", value=off.get("date") or "")
            service_type = st.text_input("Service type", value=off.get("service_type") or "")
            project_ref = st.text_input("Project reference", value=off.get("project_reference") or "")
            client_name = st.text_input("Client name", value=off.get("client_name") or "")
            vat = st.text_input("VAT number", value=off.get("vat_number") or "")
        with c2:
            addr = st.text_input("Address", value=off.get("address") or "")
            city = st.text_input("City", value=off.get("city") or "")
            country = st.text_input("Country", value=off.get("country") or "")
            postcode = st.text_input("Postcode", value=off.get("postcode") or "")
            phone = st.text_input("Phone", value=off.get("phone") or "")
            email = st.text_input("Email", value=off.get("email") or "")
        services = st.text_area(
            "Services offered", value=off.get("services_description") or "",
            height=180,
        )
        status = st.selectbox(
            "Status", ["DRAFT", "SENT", "ACCEPTED", "REJECTED", "WITHDRAWN"],
            index=["DRAFT", "SENT", "ACCEPTED", "REJECTED", "WITHDRAWN"].index(
                off.get("status") or "DRAFT"
            ),
        )
        sa, sb = st.columns(2)
        with sa:
            save = st.form_submit_button("💾 Save", type="primary", use_container_width=True)
        with sb:
            cancel = st.form_submit_button("Cancel", use_container_width=True)
    if save:
        db.update_offer(
            oid,
            offer_number=offer_number.strip(),
            date=offer_date.strip(),
            service_type=service_type.strip(),
            project_reference=project_ref.strip(),
            client_name=client_name.strip(),
            vat_number=vat.strip(),
            address=addr.strip(),
            city=city.strip(),
            country=country.strip(),
            postcode=postcode.strip(),
            phone=phone.strip(),
            email=email.strip(),
            services_description=services,
            status=status,
        )
        st.session_state[f"edit_offer_{oid}"] = False
        st.toast("Offer updated ✓")
        st.rerun()
    if cancel:
        st.session_state[f"edit_offer_{oid}"] = False
        st.rerun()


def _render_action_forms(lead_id: str) -> None:
    if st.session_state.get("show_form_meeting"):
        with st.form(key=f"form_meet_{lead_id}", clear_on_submit=True):
            st.markdown("**Schedule meeting**")
            d = st.date_input("Date", value=date.today() + timedelta(days=2))
            t = st.text_input("Time (e.g., 10:00 CET)", value="10:00 CET")
            notes = st.text_area("Notes", height=70)
            c1, c2 = st.columns(2)
            with c1:
                submit = st.form_submit_button("Schedule", type="primary")
            with c2:
                cancel = st.form_submit_button("Cancel")
        if submit:
            actions.schedule_meeting(lead_id, when=f"{d.isoformat()} {t}", notes=notes)
            st.session_state["show_form_meeting"] = False
            st.toast("Meeting scheduled")
            st.rerun()
        if cancel:
            st.session_state["show_form_meeting"] = False
            st.rerun()

    if st.session_state.get("show_form_nurture"):
        with st.form(key=f"form_nurture_{lead_id}", clear_on_submit=True):
            st.markdown("**Move to nurture**")
            d = st.date_input("Re-engage on", value=date.today() + timedelta(days=60))
            notes = st.text_area("Notes", height=70)
            c1, c2 = st.columns(2)
            with c1:
                submit = st.form_submit_button("Move to Nurture", type="primary")
            with c2:
                cancel = st.form_submit_button("Cancel")
        if submit:
            actions.move_to_nurture(lead_id, reengage_on=d.isoformat(), notes=notes)
            st.session_state["show_form_nurture"] = False
            st.toast("Moved to Nurture")
            st.rerun()
        if cancel:
            st.session_state["show_form_nurture"] = False
            st.rerun()

    if st.session_state.get("show_form_won"):
        with st.form(key=f"form_won_{lead_id}", clear_on_submit=True):
            st.markdown("**Close — Won**")
            value = st.number_input("Deal value (EUR)", min_value=0.0, value=10000.0, step=500.0)
            notes = st.text_area("Notes", height=70)
            c1, c2 = st.columns(2)
            with c1:
                submit = st.form_submit_button("Mark as Won", type="primary")
            with c2:
                cancel = st.form_submit_button("Cancel")
        if submit:
            actions.close_won(lead_id, deal_value_eur=float(value), notes=notes)
            st.session_state["show_form_won"] = False
            st.toast("Closed — Won 🎉")
            st.rerun()
        if cancel:
            st.session_state["show_form_won"] = False
            st.rerun()

    if st.session_state.get("show_form_lost"):
        with st.form(key=f"form_lost_{lead_id}", clear_on_submit=True):
            st.markdown("**Close — Lost**")
            reason = st.selectbox(
                "Reason",
                ["No budget", "Wrong timing", "Internal team handles it", "Went with competitor",
                 "No response after follow-ups", "Other"],
            )
            notes = st.text_area("Notes", height=70)
            c1, c2 = st.columns(2)
            with c1:
                submit = st.form_submit_button("Mark as Lost", type="primary")
            with c2:
                cancel = st.form_submit_button("Cancel")
        if submit:
            actions.close_lost(lead_id, reason=reason, notes=notes)
            st.session_state["show_form_lost"] = False
            st.toast("Closed — Lost")
            st.rerun()
        if cancel:
            st.session_state["show_form_lost"] = False
            st.rerun()

    if st.session_state.get("show_form_note"):
        with st.form(key=f"form_note_{lead_id}", clear_on_submit=True):
            st.markdown("**Add note**")
            text = st.text_area("Note", height=100)
            c1, c2 = st.columns(2)
            with c1:
                submit = st.form_submit_button("Save note", type="primary")
            with c2:
                cancel = st.form_submit_button("Cancel")
        if submit and text.strip():
            actions.add_note(lead_id, text.strip())
            st.session_state["show_form_note"] = False
            st.toast("Note added")
            st.rerun()
        if cancel:
            st.session_state["show_form_note"] = False
            st.rerun()


# ---------------------------------------------------------------------------
# Tab 3 — Analytics (uses lead-level data)
# ---------------------------------------------------------------------------


def _analytics_view() -> None:
    leads = db.get_leads_with_join()
    sc = db.lead_stage_counts()
    tc = db.lead_tier_counts()
    cc = db.lead_country_counts(limit=12)
    es = db.entity_stats()

    # Coverage row
    cov1, cov2, cov3, cov4 = st.columns(4)
    cov1.metric("Entities", es["entities"])
    cov2.metric("Total contacts", es["contacts"])
    cov3.metric("Active leads", es["leads"])
    coverage = (es["entities_with_leads"] / es["entities"] * 100) if es["entities"] else 0
    cov4.metric("Coverage", f"{coverage:.0f}%", help="% of entities with at least one active lead")

    if not leads:
        st.caption("_no leads yet — promote contacts in the Entity Cards tab to populate this view_")
        return

    st.markdown("---")

    # Funnel
    st.markdown("### Conversion funnel")
    funnel_stages = [
        ("IDENTIFIED", "Identified"),
        ("OUTREACH_SENT", "Outreach sent"),
        ("RESPONDED", "Responded"),
        ("MEETING_SCHEDULED", "Meeting"),
        ("CLOSED_WON", "Closed won"),
    ]
    stage_index = {s: i for i, s in enumerate(db.PIPELINE_STAGES)}
    cumulative: dict[str, int] = {}
    for s, _ in funnel_stages:
        idx = stage_index.get(s, 0)
        cumulative[s] = sum(
            1 for l in leads
            if stage_index.get(l.get("stage", "IDENTIFIED"), 0) >= idx
            and l.get("stage") != "CLOSED_LOST"
        )
    max_n = max(cumulative.values()) or 1
    for s, label in funnel_stages:
        n = cumulative[s]
        width = int((n / max_n) * 480)
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:10px;margin:8px 0;">'
            f'<div style="width:160px;font-size:0.9rem;">{label}</div>'
            f'<div style="background:{STAGE_COLORS[s]};height:24px;width:{width}px;border-radius:4px;"></div>'
            f'<div style="font-weight:600;color:#1a1a1a;">{n}</div>'
            f"</div>",
            unsafe_allow_html=True,
        )

    st.markdown("---")
    cc1, cc2, cc3 = st.columns(3)
    with cc1:
        st.markdown("**Leads by stage**")
        df = pd.DataFrame(
            {"Stage": [STAGE_LABELS[s] for s in db.PIPELINE_STAGES],
             "Count": [sc.get(s, 0) for s in db.PIPELINE_STAGES]}
        ).set_index("Stage")
        st.bar_chart(df, horizontal=True)
    with cc2:
        st.markdown("**Leads by tier**")
        labels_map = {1: "Active Partner", 2: "Past Partner", 3: "Known Entity, New Contact", 4: "Cold Prospect"}
        if tc:
            df = pd.DataFrame(
                {"Tier": [labels_map[t] for t in sorted(tc.keys())],
                 "Count": [tc[t] for t in sorted(tc.keys())]}
            ).set_index("Tier")
            st.bar_chart(df)
        else:
            st.caption("_no tier data_")
    with cc3:
        st.markdown("**Top countries**")
        if cc:
            df = pd.DataFrame(cc, columns=["Country", "Count"]).set_index("Country")
            st.bar_chart(df)
        else:
            st.caption("_no country data yet_")

    pipe_value = sum((l.get("deal_value_eur") or 0) for l in leads if l.get("stage") != "CLOSED_LOST")
    won_value = sum((l.get("deal_value_eur") or 0) for l in leads if l.get("stage") == "CLOSED_WON")
    pv1, pv2, pv3 = st.columns(3)
    pv1.metric("Pipeline value (incl. won)", f"€{pipe_value:,.0f}")
    pv2.metric("Closed Won value", f"€{won_value:,.0f}")
    sent_or_later = sum(sc.get(s, 0) for s in (
        "OUTREACH_SENT", "RESPONDED", "QUALIFYING", "MEETING_SCHEDULED",
        "PROPOSAL_SENT", "CLOSED_WON", "CLOSED_LOST",
    ))
    responded_or_later = sum(sc.get(s, 0) for s in (
        "RESPONDED", "QUALIFYING", "MEETING_SCHEDULED",
        "PROPOSAL_SENT", "CLOSED_WON",
    ))
    response_rate = 100.0 * responded_or_later / max(1, sent_or_later)
    pv3.metric("Response rate", f"{response_rate:.1f}%")
