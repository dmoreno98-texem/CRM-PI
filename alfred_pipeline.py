"""
Alfred Outreach Pipeline v2 — orchestrator.

Replaces hunter_process.py with a 3-stage pipeline backed by separate modules:

  1. contact_classifier.run()       — parse Excel, classify, deterministic priority
  2. trojan_horse_generator.run()   — Claude generates 8 strategic inputs (batched)
  3. email_drafter.run()            — Claude drafts emails using the 4-phase framework

Then writes:
  - alfred_outreach_v2.xlsx  (one sheet, all contacts, full data + email draft)
  - enrichment_queue.json    (entities with missing contact info, ready for Apollo)

Apollo is a separate, manual step:  python apollo_enrichment.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent

# ---------------------------------------------------------------------------
# Auto-install third-party dependencies before any module-level imports.
# ---------------------------------------------------------------------------

REQUIRED_PACKAGES = {
    "openpyxl": "openpyxl",
    "dotenv": "python-dotenv",
    "anthropic": "anthropic",
    "requests": "requests",
}


def _ensure_packages() -> None:
    missing: list[str] = []
    for module, package in REQUIRED_PACKAGES.items():
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    if missing:
        print(f"[setup] Installing missing packages: {', '.join(missing)}")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet", *missing]
        )


_ensure_packages()

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

import contact_classifier  # noqa: E402
import trojan_horse_generator  # noqa: E402
import email_drafter  # noqa: E402

OUTPUT_XLSX = ROOT / "alfred_outreach_v2.xlsx"
ENRICHMENT_QUEUE = ROOT / "enrichment_queue.json"

XLSX_HEADERS = [
    "Entity Name", "Short Name", "Country", "PIC",
    "Contact Name", "Contact Email", "Contact Role",
    "Project", "Our Role", "Their Role",
    "Relationship Quality", "Notes",
    "Tier", "Tier Label",
    "Pain Point", "Trojan Horse", "Contact Excuse",
    "Email Subject", "Email Body",
    "Language", "Priority Score",
    "Status", "Needs Apollo Enrichment",
]

COLUMN_WIDTHS = {
    "Entity Name": 38, "Short Name": 14, "Country": 12, "PIC": 14,
    "Contact Name": 22, "Contact Email": 30, "Contact Role": 26,
    "Project": 12, "Our Role": 28, "Their Role": 30,
    "Relationship Quality": 40, "Notes": 18,
    "Tier": 6, "Tier Label": 18,
    "Pain Point": 40, "Trojan Horse": 50, "Contact Excuse": 40,
    "Email Subject": 50, "Email Body": 80,
    "Language": 8, "Priority Score": 8,
    "Status": 16, "Needs Apollo Enrichment": 14,
}


def _row_for(contact: dict, inputs: dict, email: dict) -> list:
    inputs = inputs or {}
    email = email or {}
    if "error" in inputs:
        pain = trojan = excuse = ""
    else:
        pain = inputs.get("pain_point", "") or ""
        trojan = inputs.get("trojan_horse", "") or ""
        excuse = inputs.get("contact_excuse", "") or ""
    if "error" in email:
        subj = body = ""
    else:
        subj = email.get("subject", "") or ""
        body = email.get("body", "") or ""
    return [
        contact.get("entity_name", ""),
        contact.get("short_name", ""),
        contact.get("country", ""),
        contact.get("pic_number", ""),
        contact.get("contact_name", ""),
        contact.get("contact_email", ""),
        contact.get("contact_role", ""),
        contact.get("project", ""),
        contact.get("our_role", ""),
        contact.get("their_role", ""),
        contact.get("relationship_quality", ""),
        contact.get("notes", ""),
        contact.get("tier", ""),
        contact.get("tier_label", ""),
        pain, trojan, excuse,
        subj, body,
        contact.get("language", ""),
        contact.get("priority_score", ""),
        "Ready" if contact.get("status") == "ready" else "Needs Enrichment",
        "Yes" if contact.get("needs_apollo_enrichment") else "No",
    ]


def write_excel(contacts: list[dict], inputs_by_id: dict, emails_by_id: dict) -> None:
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
        cell.alignment = Alignment(horizontal="left", vertical="center")

    rows = sorted(
        contacts,
        key=lambda c: (
            0 if c.get("status") == "ready" else 1,
            -int(c.get("priority_score") or 0),
            c.get("entity_name", "") or "",
        ),
    )
    for c in rows:
        ws.append(_row_for(c, inputs_by_id.get(c["id"], {}), emails_by_id.get(c["id"], {})))

    for col_idx, header in enumerate(XLSX_HEADERS, 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = COLUMN_WIDTHS.get(header, 18)

    wrap = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            cell.alignment = wrap

    ws.freeze_panes = "A2"
    wb.save(OUTPUT_XLSX)


def write_enrichment_queue(contacts: list[dict]) -> int:
    """One Apollo lookup per (entity, country) pair, even if multiple projects share the gap."""
    queue: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for c in contacts:
        if c.get("status") != "needs_enrichment":
            continue
        key = (
            (c.get("entity_name") or "").lower().strip(),
            (c.get("country") or "").lower().strip(),
        )
        if key in seen:
            continue
        seen.add(key)
        queue.append({
            "id": c["id"],
            "entity_name": c.get("entity_name"),
            "short_name": c.get("short_name"),
            "country": c.get("country"),
            "pic_number": c.get("pic_number"),
            "project": c.get("project"),
            "missing_fields": c.get("missing_fields", []),
            "known_contact_name": c.get("contact_name") or None,
            "known_contact_email": c.get("contact_email") or None,
        })
    ENRICHMENT_QUEUE.write_text(json.dumps(queue, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(queue)


def main() -> None:
    print("=" * 64)
    print(" Alfred Outreach Pipeline v2")
    print("=" * 64)

    print("\n[1/4] Parsing & classifying contacts")
    contacts = contact_classifier.run()

    print("\n[2/4] Generating Trojan Horse inputs (Claude, batched)")
    inputs = trojan_horse_generator.run()
    inputs_by_id = {x.get("id"): x for x in inputs if x.get("id")}

    print("\n[3/4] Drafting emails (Claude, batched)")
    emails = email_drafter.run()
    emails_by_id = {x.get("id"): x for x in emails if x.get("id")}

    print("\n[4/4] Writing outputs")
    write_excel(contacts, inputs_by_id, emails_by_id)
    queue_size = write_enrichment_queue(contacts)
    drafted = sum(1 for e in emails if "error" not in e and e.get("subject"))
    print(f"  {OUTPUT_XLSX.name}      ({len(contacts)} rows, {drafted} with emails)")
    print(f"  {ENRICHMENT_QUEUE.name}   ({queue_size} entities flagged for Apollo)")

    print("\nDone.")
    print(f"  Next:  python apollo_enrichment.py   (fills missing contacts via Apollo.io)")


if __name__ == "__main__":
    main()
