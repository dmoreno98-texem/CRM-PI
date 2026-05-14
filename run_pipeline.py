"""
Alfred — main pipeline orchestrator.

Usage
-----
  python run_pipeline.py --input "PAST PROJECTS PARTNERS.xlsx" --format partner
  python run_pipeline.py --input contacts.xlsx --format simple
  python run_pipeline.py --input ... --format partner --dry-run
  python run_pipeline.py --input ... --format partner --limit 3

Stages
------
  1. Parse the Excel into a list of contact dicts.
  2. Classify (rule-based, no LLM)
  3. Trojan horse generation (LLM, batched)
  4. Email drafting (LLM, batched)
  5. Save to output/outreach_YYYYMMDD.xlsx

Flags
-----
  --dry-run   Skip steps 3 and 4. Useful for parsing/classification debugging.
  --limit N   Truncate to the first N contacts before classification.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))  # ensure agents/ and skills/ are importable

from agents import classifier, trojan_horse, messenger  # noqa: E402
from dashboard import db as crm_db  # noqa: E402

OUTPUT_DIR = ROOT / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# Excel parsers
# ---------------------------------------------------------------------------

PARTNER_FIELD_MAP = {
    "entity name": "entity_name",
    "short name / acronym": "short_name",
    "short name": "short_name",
    "country": "country",
    "pic number": "pic_number",
    "main contact name": "contact_name",
    "main contact email": "contact_email",
    "main contact role in organisation": "contact_role",
    "main contact role": "contact_role",
    "other contacts": "other_contacts",
    "project we worked together": "project",
    "our role / their role": "_roles_combined",
    "relationship quality": "relationship_quality",
    "notes": "notes",
}


def _norm(value) -> str:
    return "" if value is None else str(value).strip()


def _norm_label(value) -> str:
    return _norm(value).lower()


def _clean_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _split_roles(combined: str) -> tuple[str, str]:
    if not combined:
        return "", ""
    if "/" in combined:
        ours, theirs = combined.split("/", 1)
        return ours.strip(), theirs.strip()
    return combined.strip(), ""


def _id_for(record: dict) -> str:
    short = (record.get("short_name") or record.get("entity_name") or "X")
    short = _strip_accents(short).upper()
    short = re.sub(r"[^A-Z0-9]+", "_", short).strip("_")[:24]
    project = (record.get("project") or "X")
    project = _strip_accents(project).upper()
    project = re.sub(r"[^A-Z0-9]+", "_", project).strip("_")[:18]
    contact = record.get("contact_name") or ""
    contact_tag = ""
    if contact:
        first = _strip_accents(contact).split()
        if first:
            contact_tag = re.sub(r"[^A-Z0-9]+", "", first[0].upper())[:12]
    parts = [project, short]
    if contact_tag:
        parts.append(contact_tag)
    return "_".join(parts)


def _is_proposal_only(roles_combined: str) -> bool:
    if not roles_combined:
        return False
    rl = roles_combined.lower()
    return any(t in rl for t in ("proposal preparation", "scientific preparation", "project preparation"))


def process_partner_excel(path: Path) -> list[dict]:
    """Horizontal layout: every 3 columns = one partner, 13 rows of labelled data."""
    wb = openpyxl.load_workbook(path, data_only=True)
    contacts: list[dict] = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for start in range(1, ws.max_column + 1, 3):
            record: dict = {"source": "partner_excel", "source_sheet": sheet_name}
            for row in range(2, 14):
                label = _norm_label(ws.cell(row=row, column=start).value)
                if not label:
                    continue
                key = PARTNER_FIELD_MAP.get(label)
                if not key:
                    continue
                value = _clean_value(ws.cell(row=row, column=start + 1).value)
                if value:
                    record[key] = value
            if not record.get("entity_name"):
                continue
            if not record.get("project"):
                record["project"] = sheet_name
            roles_combined = record.pop("_roles_combined", "")
            our_role, their_role = _split_roles(roles_combined)
            record["our_role"] = our_role
            record["their_role"] = their_role
            record["is_proposal_only"] = _is_proposal_only(roles_combined)
            record["id"] = _id_for(record)
            contacts.append(record)
    return contacts


# Common header aliases used by process_simple_excel.
SIMPLE_FIELD_ALIASES = {
    "entity_name":  ("entity name", "entity", "company", "organisation", "organization", "institution"),
    "short_name":   ("short name", "acronym", "short", "abbreviation"),
    "country":      ("country", "location"),
    "contact_name": ("contact name", "name", "full name", "contact", "person"),
    "contact_email":("email", "contact email", "e-mail", "mail"),
    "contact_role": ("role", "title", "job title", "position", "contact role"),
    "project":      ("project", "project name", "programme", "program"),
    "relationship_quality": ("relationship", "relationship quality", "notes on relationship"),
    "notes":        ("notes", "comments", "remarks"),
    "pic_number":   ("pic", "pic number", "pic code"),
}


def _match_header(header: str) -> str | None:
    h = header.strip().lower()
    for canonical, aliases in SIMPLE_FIELD_ALIASES.items():
        if h in aliases:
            return canonical
    return None


def process_simple_excel(path: Path) -> list[dict]:
    """Vertical layout: header row + one row per contact. Tolerant of column-name variation."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active  # use the first sheet

    headers_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    col_map: dict[int, str] = {}
    for idx, header in enumerate(headers_row, start=1):
        if not header:
            continue
        canonical = _match_header(str(header))
        if canonical:
            col_map[idx] = canonical

    if "entity_name" not in col_map.values():
        raise ValueError(
            f"simple-format Excel must have an 'Entity Name' column (or alias). "
            f"detected columns: {[h for h in headers_row if h]}"
        )

    contacts: list[dict] = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        record: dict = {"source": "boss_excel"}
        for idx, key in col_map.items():
            value = _clean_value(row[idx - 1]) if idx - 1 < len(row) else ""
            if value:
                record[key] = value
        if not record.get("entity_name"):
            continue
        record["id"] = _id_for(record)
        contacts.append(record)
    return contacts


# ---------------------------------------------------------------------------
# Excel writer
# ---------------------------------------------------------------------------

XLSX_HEADERS = [
    "Entity", "Contact Name", "Email", "Country", "Project",
    "Tier", "Tier Label",
    "Pain Point", "Trojan Horse",
    "Email Subject", "Email Body",
    "Language", "Priority Score", "Status",
]

COLUMN_WIDTHS = {
    "Entity": 38, "Contact Name": 22, "Email": 30, "Country": 12, "Project": 14,
    "Tier": 6, "Tier Label": 24,
    "Pain Point": 40, "Trojan Horse": 50,
    "Email Subject": 50, "Email Body": 80,
    "Language": 8, "Priority Score": 8, "Status": 18,
}


def _status_for(c: dict) -> str:
    if c.get("email_subject") and c.get("email_body"):
        return "Ready"
    if c.get("trojan_horse_error") or c.get("email_error"):
        return "Failed"
    if not c.get("contact_name") or not c.get("contact_email"):
        return "Needs Enrichment"
    return "Pending"


def _row_for(c: dict) -> list:
    return [
        c.get("entity_name", "") or "",
        c.get("contact_name", "") or "",
        c.get("contact_email", "") or "",
        c.get("country", "") or "",
        c.get("project", "") or "",
        c.get("tier", "") or "",
        c.get("tier_label", "") or "",
        c.get("pain_point", "") or "",
        c.get("trojan_horse", "") or "",
        c.get("email_subject", "") or "",
        c.get("email_body", "") or "",
        c.get("email_language", "") or c.get("language", "") or "",
        c.get("priority_score", "") or "",
        _status_for(c),
    ]


def write_outreach_xlsx(rows: list[dict], path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Outreach"
    ws.append(XLSX_HEADERS)

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="305496")
    for col_idx in range(1, len(XLSX_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill

    ordered = sorted(
        rows,
        key=lambda r: (
            0 if _status_for(r) == "Ready" else 1,
            -int(r.get("priority_score") or 0),
            r.get("entity_name", "") or "",
        ),
    )
    for r in ordered:
        ws.append(_row_for(r))

    for col_idx, header in enumerate(XLSX_HEADERS, 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = COLUMN_WIDTHS.get(header, 18)
    wrap = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            cell.alignment = wrap
    ws.freeze_panes = "A2"
    wb.save(path)


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def _summarize_tiers(contacts: list[dict]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for c in contacts:
        t = c.get("tier")
        if t is not None:
            counts[t] = counts.get(t, 0) + 1
    return counts


def populate_entity_cards(contacts: list[dict]) -> dict:
    """
    Create or update entity + contact records for every parsed row, using the
    Change 3 dedup priority:
      - entity: PIC > acronym > exact name match (handled inside upsert_entity)
      - contact: email > name match within the entity (handled inside
        upsert_contact_person)
    Existing data is never overwritten with blanks. Project lists are merged
    so the same entity/person discovered through multiple projects accumulates
    its full project history.
    Does NOT create leads — that's a manual promotion step in the CRM.
    Returns {entities: int, contacts: int}.
    """
    crm_db.init_db()
    entity_ids: set[str] = set()
    contact_ids: set[str] = set()
    for c in contacts:
        eid = crm_db.upsert_entity(
            entity_name=c.get("entity_name") or "",
            country=c.get("country"),
            short_name=c.get("short_name"),
            pic_number=c.get("pic_number"),
            sector=c.get("niche") or c.get("sector"),
            projects=c.get("project") or "",
        )
        entity_ids.add(eid)
        if c.get("contact_name"):
            cid = crm_db.upsert_contact_person(
                entity_id=eid,
                contact_name=c["contact_name"],
                contact_email=c.get("contact_email"),
                contact_role=c.get("contact_role"),
                contact_phone=c.get("phone") or c.get("contact_phone"),
                research_group=c.get("research_group"),
                linkedin_url=c.get("linkedin_url"),
                project_name=c.get("project"),
                source=c.get("source"),
                extra={k: v for k, v in c.items() if k in (
                    "their_role", "our_role", "relationship_quality",
                    "is_proposal_only",
                )},
            )
            contact_ids.add(cid)
    return {"entities": len(entity_ids), "contacts": len(contact_ids)}


def run_pipeline(contacts: list[dict], dry_run: bool = False, *, populate_cards: bool = True) -> list[dict]:
    started = time.time()

    if populate_cards:
        card_counts = populate_entity_cards(contacts)
        print(
            f"[0/4] Populated Entity Cards: {card_counts['entities']} entities, "
            f"{card_counts['contacts']} contacts"
        )

    print(f"[1/4] Classifying {len(contacts)} contacts")
    classified = classifier.classify_batch(contacts)
    tier_counts = _summarize_tiers(classified)
    for tier in sorted(tier_counts):
        label = classifier.TIER_LABELS[tier]
        print(f"      Tier {tier} ({label}): {tier_counts[tier]}")

    if dry_run:
        print("[2/4] [dry-run] skipping Trojan Horse generation")
        print("[3/4] [dry-run] skipping email drafting")
        result = classified
    else:
        print(f"[2/4] Generating Trojan Horse inputs (batch size {trojan_horse.BATCH_SIZE})")
        with_inputs = trojan_horse.generate_batch(classified)

        print(f"[3/4] Drafting emails (batch size {messenger.BATCH_SIZE})")
        result = messenger.draft_batch(with_inputs)

    today = date.today().strftime("%Y%m%d")
    out_path = OUTPUT_DIR / f"outreach_{today}.xlsx"
    print(f"[4/4] Writing {out_path.relative_to(ROOT)}")
    write_outreach_xlsx(result, out_path)

    elapsed = time.time() - started
    print()
    print("Summary")
    print(f"  Total contacts: {len(result)}")
    for tier in sorted(tier_counts):
        label = classifier.TIER_LABELS[tier]
        print(f"  Tier {tier} ({label}): {tier_counts[tier]}")
    if not dry_run:
        ready = sum(1 for c in result if _status_for(c) == "Ready")
        print(f"  Emails generated: {ready}")
    print(f"  Time taken: {elapsed:.1f}s")
    if populate_cards:
        print()
        print(f"  Entity Cards updated. Go to CRM → Entity Cards to review and "
              f"promote contacts to leads.")
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Alfred outreach pipeline")
    parser.add_argument("--input", required=True, help="path to the input Excel file")
    parser.add_argument("--format", choices=("partner", "simple"), required=True,
                        help="Excel layout: 'partner' (horizontal, 3-col blocks) or 'simple' (vertical, 1 row per contact)")
    parser.add_argument("--dry-run", action="store_true", help="skip LLM calls; only parse + classify")
    parser.add_argument("--limit", type=int, default=None, help="process only the first N contacts (for testing)")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.is_absolute():
        in_path = ROOT / args.input
    if not in_path.exists():
        print(f"input not found: {in_path}", file=sys.stderr)
        sys.exit(2)

    print(f"Reading {in_path.name} ({args.format} format)")
    if args.format == "partner":
        contacts = process_partner_excel(in_path)
    else:
        contacts = process_simple_excel(in_path)
    print(f"  Parsed {len(contacts)} contacts")

    if args.limit and args.limit < len(contacts):
        contacts = contacts[: args.limit]
        print(f"  Limit applied: keeping first {args.limit}")

    run_pipeline(contacts, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
