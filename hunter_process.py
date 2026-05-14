"""
hunter_process.py

Parse past EU project partners from PAST PROJECTS PARTNERS.xlsx, deduplicate
entities that appear in multiple projects, classify each row as COMPLETE or
PARTIAL, and — for COMPLETE rows — generate personalized outreach via Claude.

Outputs:
  - outreach_package.xlsx   one row per unique entity (all data + email draft + priority)
  - enrichment_needed.json  entities with entity name but missing contact or email
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import openpyxl
from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from anthropic import Anthropic

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

load_dotenv()
API_KEY = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
if not API_KEY:
    sys.exit("ERROR: ANTHROPIC_API_KEY not set in .env")

client = Anthropic(api_key=API_KEY)
MODEL = "claude-sonnet-4-5"

ROOT = Path(__file__).parent
INPUT_FILE = ROOT / "PAST PROJECTS PARTNERS.xlsx"
OUTPUT_XLSX = ROOT / "outreach_package.xlsx"
OUTPUT_JSON = ROOT / "enrichment_needed.json"

# Map the row-1 labels inside each partner block to internal field names.
FIELD_MAP = {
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
    "our role / their role": "roles",
    "relationship quality": "relationship_quality",
    "notes": "notes",
}

LANGUAGE_BY_COUNTRY = {
    "SPAIN": "ES", "ESPANA": "ES", "ESPAÑA": "ES",
    "PORTUGAL": "PT",
    "ITALY": "IT", "ITALIA": "IT",
    "FRANCE": "FR",
    "GERMANY": "DE", "DEUTSCHLAND": "DE",
    "IRELAND": "EN",
    "UK": "EN", "UNITED KINGDOM": "EN", "ENGLAND": "EN",
    "GREECE": "EN",
    "LATVIA": "EN",
    "NETHERLANDS": "EN", "BELGIUM": "EN", "DENMARK": "EN",
    "SWEDEN": "EN", "FINLAND": "EN", "NORWAY": "EN",
}

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _norm_label(value) -> str:
    return "" if value is None else str(value).strip().lower()


def _norm_key(value) -> str:
    """Normalize a name for deduplication: strip accents, lowercase, collapse non-alphanum."""
    if not value:
        return ""
    s = str(value).strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _clean(value):
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        # Preserve PIC numbers as strings without trailing .0
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    return str(value).strip()


def parse_workbook(path: Path) -> list[dict]:
    """Walk each sheet in 3-column strides; each block is one partner."""
    wb = openpyxl.load_workbook(path, data_only=True)
    partners: list[dict] = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for start in range(1, ws.max_column + 1, 3):
            record: dict = {"source_sheet": sheet_name}
            for row in range(2, 14):  # labels live on rows 2..13
                label = _norm_label(ws.cell(row=row, column=start).value)
                if not label:
                    continue
                key = FIELD_MAP.get(label)
                if not key:
                    continue
                value = _clean(ws.cell(row=row, column=start + 1).value)
                if value:
                    record[key] = value
            if record.get("entity_name"):
                partners.append(record)
    return partners


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


MERGEABLE_TEXT = {"relationship_quality", "roles", "other_contacts", "notes", "contact_role"}


def dedupe(partners: list[dict]) -> list[dict]:
    """Merge entities that appear in >1 sheet. Match by short-name first, else entity-name."""
    merged: dict[str, dict] = {}
    for p in partners:
        key = _norm_key(p.get("short_name")) or _norm_key(p.get("entity_name"))
        if not key:
            continue
        if key not in merged:
            merged[key] = dict(p)
            continue

        existing = merged[key]

        # Accumulate projects and source sheets.
        projects = {x.strip() for x in (existing.get("project", ""), p.get("project", "")) if x}
        existing["project"] = ", ".join(sorted(projects))

        sheets = {existing.get("source_sheet"), p.get("source_sheet")}
        existing["source_sheet"] = ", ".join(sorted(s for s in sheets if s))

        # Fill gaps, and for freeform text fields, concatenate distinct entries.
        for field, value in p.items():
            if field in ("project", "source_sheet") or not value:
                continue
            cur = existing.get(field)
            if not cur:
                existing[field] = value
            elif field in MERGEABLE_TEXT and _norm_key(cur) != _norm_key(value):
                existing[field] = f"{cur} | {value}"
    return list(merged.values())


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def classify(p: dict) -> str:
    has_entity = bool(p.get("entity_name"))
    has_name = bool(p.get("contact_name"))
    email = p.get("contact_email", "")
    has_email = bool(email) and "@" in email and "." in email
    return "COMPLETE" if (has_entity and has_name and has_email) else "PARTIAL"


def detect_language(country: str | None) -> str:
    if not country:
        return "EN"
    return LANGUAGE_BY_COUNTRY.get(str(country).strip().upper(), "EN")


# ---------------------------------------------------------------------------
# Outreach generation via Claude
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = """You write warm, professional outreach emails for an EU R&D project management consultancy to FORMER project partners (not cold prospects).

SERVICE on offer:
  EU R&D project management — from Grant Agreement signing to final deliverables and audits.
  Flexible engagement: full management or hourly packages.
  10+ years experience with Horizon Europe, H2020, PRIMA, Interreg, EIC.
  Expert use of the Funding & Tenders Portal, SyGMa, ECAS.

PITCH ANGLE (adapt, don't copy verbatim):
  "EU project management consumes time and energy. Between technical reports, financial
   reports and consortium coordination, entities lose focus on the science. We take on
   that weight — from GA to final deliverable — so you can focus on results."

OBJECTION HANDLING (weave in only where it naturally fits, never force all three):
  - "We already have admin staff" → "We complement, not replace — we cover peaks and specialized tasks."
  - Cost concerns → "Clients recover the cost by avoiding errors that cost much more."
  - Prefer internal → "Our experience curve across programmes saves time and risk."

STYLE RULES:
  - Open by referencing the SPECIFIC project shared with the recipient and the relationship context.
  - If the relationship is described as long/good, reflect that warmth. If new/raw, be respectful and reintroduce briefly.
  - Address the contact by first name.
  - 2–3 short paragraphs, plain text. Close with a soft proposal: a 20–30 minute call to learn about their current portfolio.
  - Sign-off: "Best regards," with no signature block (the sender fills that in).
  - Write in the TARGET LANGUAGE supplied by the user (ES, EN, PT, IT, FR, DE).

PRIORITY SCORE (1–10, integer):
  Start at 4. Add:
    +3 if relationship quality reads as "good / long" or similar positive history
    +1 if it reads as "new / raw / first collaboration"
    +3 if their role includes "Coordinator" or "Project Coordinator"
    +2 if their role includes "WP leader"
    +1 if research institute / university / RTO
    +1 if company / SME
  Clamp to 1–10.

OUTPUT FORMAT — raw JSON only, no code fences, no commentary. Schema:
{
  "subject":  "<email subject in the target language, <= 80 chars>",
  "body":     "<email body in the target language; paragraphs separated by \\n\\n; ends with 'Best regards,' translated>",
  "language": "<ES|EN|PT|IT|FR|DE>",
  "priority": <integer 1-10>
}"""


def _first_name(full_name: str) -> str:
    if not full_name:
        return ""
    # Strip honorifics, take first token.
    cleaned = re.sub(r"^(dr\.?|prof\.?|mr\.?|mrs\.?|ms\.?)\s+", "", full_name.strip(), flags=re.I)
    return cleaned.split()[0] if cleaned else full_name


def generate_outreach(partner: dict, target_lang: str, max_attempts: int = 3) -> dict:
    prompt = f"""Generate outreach for this former partner.

Recipient first name: {_first_name(partner.get('contact_name', ''))}
Contact full name:    {partner.get('contact_name', '')}
Contact role:         {partner.get('contact_role', 'unknown')}
Entity:               {partner.get('entity_name', '')}
Short name / acronym: {partner.get('short_name', '')}
Country:              {partner.get('country', '')}

Project(s) we shared: {partner.get('project', '')}
Our role / their role on that project: {partner.get('roles', '')}
Relationship quality notes: {partner.get('relationship_quality', '(not recorded)')}
Other contacts on their side: {partner.get('other_contacts', '')}

Write in language: {target_lang}
Return raw JSON only."""

    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = client.messages.create(
                model=MODEL,
                max_tokens=1500,
                temperature=0.6,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                match = re.search(r"\{.*\}", text, re.DOTALL)
                if match:
                    return json.loads(match.group(0))
                raise ValueError(f"no JSON object in model reply: {text[:200]}")
        except Exception as e:
            last_err = e
            if attempt < max_attempts:
                time.sleep(2 * attempt)
    raise RuntimeError(f"outreach generation failed after {max_attempts} attempts: {last_err}")


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


XLSX_HEADERS = [
    "status", "priority", "language",
    "entity_name", "short_name", "country", "pic_number",
    "contact_name", "contact_email", "contact_role", "other_contacts",
    "project", "roles", "relationship_quality", "notes",
    "source_sheet",
    "subject", "body",
]


def write_xlsx(rows: list[dict], path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Outreach"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="305496")
    ws.append(XLSX_HEADERS)
    for col_idx in range(1, len(XLSX_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")

    ordered = sorted(
        rows,
        key=lambda r: (
            0 if r.get("status") == "COMPLETE" else 1,
            -int(r.get("priority") or 0),
            r.get("entity_name", ""),
        ),
    )
    for r in ordered:
        ws.append([r.get(h, "") for h in XLSX_HEADERS])

    widths = {
        "status": 10, "priority": 8, "language": 8,
        "entity_name": 40, "short_name": 14, "country": 12, "pic_number": 14,
        "contact_name": 24, "contact_email": 32, "contact_role": 28, "other_contacts": 24,
        "project": 18, "roles": 40, "relationship_quality": 50, "notes": 24,
        "source_sheet": 18, "subject": 50, "body": 80,
    }
    for col_idx, header in enumerate(XLSX_HEADERS, 1):
        letter = get_column_letter(col_idx)
        ws.column_dimensions[letter].width = widths.get(header, 18)

    wrap = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            cell.alignment = wrap

    ws.freeze_panes = "A2"
    wb.save(path)


def write_enrichment_json(rows: list[dict], path: Path) -> None:
    payload = []
    for r in rows:
        missing = []
        if not r.get("contact_name"):
            missing.append("contact_name")
        email = r.get("contact_email", "")
        if not email or "@" not in email or "." not in email:
            missing.append("contact_email")
        payload.append({
            "entity_name": r.get("entity_name"),
            "short_name": r.get("short_name"),
            "country": r.get("country"),
            "pic_number": r.get("pic_number"),
            "known_contact_name": r.get("contact_name") or None,
            "known_contact_email": r.get("contact_email") or None,
            "project": r.get("project"),
            "source_sheet": r.get("source_sheet"),
            "missing_fields": missing,
        })
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    print(f"[1/4] Parsing {INPUT_FILE.name}")
    partners = parse_workbook(INPUT_FILE)
    print(f"      {len(partners)} partner rows read across sheets")

    print("[2/4] Deduplicating entities across sheets")
    partners = dedupe(partners)
    print(f"      {len(partners)} unique entities after merge")

    complete: list[dict] = []
    partial: list[dict] = []
    for p in partners:
        p["status"] = classify(p)
        (complete if p["status"] == "COMPLETE" else partial).append(p)
    print(f"      COMPLETE: {len(complete)}   PARTIAL: {len(partial)}")

    print(f"[3/4] Generating outreach drafts via {MODEL}")
    for i, p in enumerate(complete, 1):
        lang = detect_language(p.get("country"))
        tag = p.get("short_name") or p.get("entity_name", "")[:40]
        print(f"      ({i}/{len(complete)}) {tag:<20} country={p.get('country','?'):<12} lang={lang}")
        try:
            out = generate_outreach(p, lang)
            p["subject"] = out.get("subject", "")
            p["body"] = out.get("body", "")
            p["language"] = out.get("language", lang)
            try:
                p["priority"] = max(1, min(10, int(out.get("priority", 5))))
            except (TypeError, ValueError):
                p["priority"] = 5
        except Exception as e:
            print(f"         ! generation failed: {e}")
            p["subject"] = ""
            p["body"] = ""
            p["language"] = lang
            p["priority"] = 0

    for p in partial:
        p["language"] = detect_language(p.get("country"))
        p["priority"] = ""
        p["subject"] = ""
        p["body"] = ""

    print("[4/4] Writing outputs")
    write_xlsx(complete + partial, OUTPUT_XLSX)
    write_enrichment_json(partial, OUTPUT_JSON)
    print(f"      {OUTPUT_XLSX.name}        ({len(complete) + len(partial)} rows)")
    print(f"      {OUTPUT_JSON.name}   ({len(partial)} entities flagged for Apollo.io)")


if __name__ == "__main__":
    main()
