"""
Module 1 — Parser + Classifier.

Reads PAST PROJECTS PARTNERS.xlsx and emits one record per (entity, project)
pair. Adds tier, language and a deterministic priority score. Flags rows that
mention "proposal preparation" so downstream prompts frame around proposal
experience rather than implementation.

Critical v2 changes vs hunter_process.py:
  - NO entity-level merging across projects. Same entity in REWEAVE and CIRIN
    becomes two separate outreach targets with independent project context.
  - "Our Role / Their Role" is split into two columns.
  - is_proposal_only flag carries forward into prompts.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import openpyxl

ROOT = Path(__file__).parent
INPUT_FILE_CANDIDATES = [
    ROOT / "PAST PROJECTS PARTNERS.xlsx",
    ROOT / "PAST_PROJECTS_PARTNERS.xlsx",
]
OUTPUT_JSON = ROOT / "classified_contacts.json"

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
    "our role / their role": "_roles_combined",
    "relationship quality": "relationship_quality",
    "notes": "notes",
}

LANGUAGE_BY_COUNTRY = {
    "SPAIN": "ES", "ESPANA": "ES",
    "PORTUGAL": "PT",
    "ITALY": "IT", "ITALIA": "IT",
    "FRANCE": "FR",
    "GERMANY": "DE", "DEUTSCHLAND": "DE", "AUSTRIA": "DE", "SWITZERLAND": "DE",
    "IRELAND": "EN",
    "UK": "EN", "UNITED KINGDOM": "EN", "ENGLAND": "EN", "SCOTLAND": "EN",
    "GREECE": "EN",
    "LATVIA": "EN", "LITHUANIA": "EN", "ESTONIA": "EN",
    "NETHERLANDS": "EN", "BELGIUM": "EN", "DENMARK": "EN",
    "SWEDEN": "EN", "FINLAND": "EN", "NORWAY": "EN",
    "POLAND": "EN", "CZECHIA": "EN", "SLOVAKIA": "EN", "HUNGARY": "EN",
    "ROMANIA": "EN", "BULGARIA": "EN", "CROATIA": "EN", "SLOVENIA": "EN",
    "TURKIYE": "EN", "TURKEY": "EN",
    "BRUSSELS": "EN",
}


def _norm_label(value) -> str:
    return "" if value is None else str(value).strip().lower()


def _clean(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _id_for(record: dict) -> str:
    short = (record.get("short_name") or record.get("entity_name") or "")
    short = _strip_accents(short).upper()
    short = re.sub(r"[^A-Z0-9]+", "_", short).strip("_")[:25]
    project = (record.get("project") or record.get("source_sheet") or "X")
    project = _strip_accents(project).upper()
    project = re.sub(r"[^A-Z0-9]+", "_", project).strip("_")[:20]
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


def _split_roles(combined: str) -> tuple[str, str]:
    if not combined:
        return "", ""
    if "/" in combined:
        ours, theirs = combined.split("/", 1)
        return ours.strip(), theirs.strip()
    return combined.strip(), ""


def _detect_language(country: str) -> str:
    key = _strip_accents(country or "").strip().upper()
    return LANGUAGE_BY_COUNTRY.get(key, "EN")


def _is_proposal_only(roles_combined: str) -> bool:
    if not roles_combined:
        return False
    rl = roles_combined.lower()
    return any(t in rl for t in (
        "proposal preparation",
        "scientific preparation",
        "project preparation",
    ))


def _tier_from_relationship(rq: str) -> tuple[int, str]:
    """
    Tier 1 — Active Partner: explicit positive language ('good', 'long', 'strong').
    Tier 2 — Past Partner:  everything else with prior shared work (default for our Excel).

    Tier 3 (known entity, new contact) and Tier 4 (cold) come from the Apollo flow,
    not from this Excel.
    """
    if not rq:
        return 2, "Past Partner"
    rl = rq.lower()
    positive = any(t in rl for t in ("good", "long", "great", "strong", "solid"))
    new_raw = any(t in rl for t in ("new", "raw", "first or one of the first"))
    if positive and not new_raw:
        return 1, "Active Partner"
    return 2, "Past Partner"


def _priority_score(record: dict) -> int:
    base = {1: 7, 2: 5, 3: 4, 4: 2}.get(record.get("tier", 2), 4)
    score = base
    role = (record.get("their_role") or "").lower() + " " + (record.get("contact_role") or "").lower()
    if "coordinator" in role:
        score += 2
    if "wp leader" in role or "work package leader" in role:
        score += 1
    entity = (record.get("entity_name") or "").lower()
    if any(t in entity for t in (
        "universita", "university", "universitat", "universidad",
        "institut", "institute", "research", "center", "centre",
    )):
        score += 1
    return max(1, min(10, score))


def parse_workbook(path: Path) -> list[dict]:
    wb = openpyxl.load_workbook(path, data_only=True)
    contacts: list[dict] = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for start in range(1, ws.max_column + 1, 3):
            record: dict = {"source_sheet": sheet_name}
            for row in range(2, 14):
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
                if not record.get("project"):
                    record["project"] = sheet_name
                contacts.append(record)
    return contacts


def classify_all(contacts: list[dict]) -> list[dict]:
    result: list[dict] = []
    for c in contacts:
        roles_combined = c.pop("_roles_combined", "")
        our_role, their_role = _split_roles(roles_combined)
        tier, tier_label = _tier_from_relationship(c.get("relationship_quality", ""))

        record = dict(c)
        record["our_role"] = our_role
        record["their_role"] = their_role
        record["tier"] = tier
        record["tier_label"] = tier_label
        record["language"] = _detect_language(record.get("country", ""))
        record["is_proposal_only"] = _is_proposal_only(roles_combined)

        missing = []
        if not record.get("contact_name"):
            missing.append("contact_name")
        email = record.get("contact_email", "")
        if not email or "@" not in email or "." not in email.split("@")[-1]:
            missing.append("contact_email")

        record["status"] = "needs_enrichment" if missing else "ready"
        record["needs_apollo_enrichment"] = bool(missing)
        record["missing_fields"] = missing
        record["id"] = _id_for(record)
        record["priority_score"] = _priority_score(record)
        result.append(record)
    return result


def find_input_file() -> Path:
    for p in INPUT_FILE_CANDIDATES:
        if p.exists():
            return p
    raise FileNotFoundError(
        f"Input Excel not found. Looked for: {[p.name for p in INPUT_FILE_CANDIDATES]}"
    )


def run() -> list[dict]:
    path = find_input_file()
    print(f"  Reading {path.name}")
    raw = parse_workbook(path)
    print(f"  Parsed {len(raw)} contact-project pairs (one per partner slot, no merging)")

    classified = classify_all(raw)
    OUTPUT_JSON.write_text(json.dumps(classified, indent=2, ensure_ascii=False), encoding="utf-8")

    by_status = {"ready": 0, "needs_enrichment": 0}
    by_tier: dict[str, int] = {}
    proposal_only = 0
    for c in classified:
        by_status[c["status"]] = by_status.get(c["status"], 0) + 1
        by_tier[c["tier_label"]] = by_tier.get(c["tier_label"], 0) + 1
        if c.get("is_proposal_only"):
            proposal_only += 1

    print(f"  Ready: {by_status['ready']}   Needs enrichment: {by_status['needs_enrichment']}")
    for label, count in by_tier.items():
        print(f"  Tier — {label}: {count}")
    print(f"  Proposal-stage only: {proposal_only}")
    print(f"  Wrote {OUTPUT_JSON.name}")
    return classified


if __name__ == "__main__":
    run()
