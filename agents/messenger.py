"""
Messenger agent — drafts emails using the 4-phase framework.

Loads its system prompt from data/prompts/messenger_system.md.
Calls skills.llm_client.generate_batch (batch_size=3) for cost efficiency.
Validates each draft via skills.email_framework.validate_body.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from skills import llm_client
from skills.email_framework import (
    DEFAULT_SENDER_FIRST_NAME,
    LANGUAGE_BY_COUNTRY,
    validate_body,
)

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "data" / "prompts" / "messenger_system.md"

BATCH_SIZE = 3


def _load_system_prompt() -> str:
    if not PROMPT_FILE.exists():
        raise FileNotFoundError(f"missing system prompt: {PROMPT_FILE}")
    return PROMPT_FILE.read_text(encoding="utf-8")


_SYSTEM_PROMPT = _load_system_prompt()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _strip_accents(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _detect_language(country: str | None) -> str:
    if not country:
        return "EN"
    return LANGUAGE_BY_COUNTRY.get(_strip_accents(str(country)).strip().upper(), "EN")


def _first_name(full: str | None) -> str:
    if not full:
        return ""
    cleaned = re.sub(r"^(dr\.?|prof\.?|mr\.?|mrs\.?|ms\.?)\s+", "", full.strip(), flags=re.I)
    return cleaned.split()[0] if cleaned else full


def _payload(contact: dict) -> dict:
    return {
        "id": contact.get("id"),
        "tier": contact.get("tier"),
        "tier_label": contact.get("tier_label"),
        "language": contact.get("language") or _detect_language(contact.get("country")),
        "is_proposal_only": contact.get("is_proposal_only", False),
        "entity_name": contact.get("entity_name"),
        "short_name": contact.get("short_name"),
        "country": contact.get("country"),
        "contact_first_name": _first_name(contact.get("contact_name")),
        "contact_full_name": contact.get("contact_name"),
        "contact_role": contact.get("contact_role"),
        "their_role": contact.get("their_role"),
        "project": contact.get("project"),
        "relationship_quality": contact.get("relationship_quality"),
        "trojan_horse_inputs": {
            "company": contact.get("company"),
            "niche": contact.get("niche"),
            "pain_point": contact.get("pain_point"),
            "trojan_horse": contact.get("trojan_horse"),
            "concrete_benefit": contact.get("concrete_benefit"),
            "social_proof": contact.get("social_proof"),
            "contact_excuse": contact.get("contact_excuse"),
            "cta_schedule": contact.get("cta_schedule"),
        },
    }


def _template(batch: list[dict]) -> str:
    return (
        "Draft an email for each of these contacts. Return JSON array only.\n\n"
        + json.dumps([_payload(c) for c in batch], ensure_ascii=False, indent=2)
    )


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def draft_email(contact: dict) -> dict:
    """Draft a single email. Returns the contact dict enriched with email fields."""
    return draft_batch([contact])[0]


def draft_batch(contacts: list[dict]) -> list[dict]:
    """Add email_subject / email_body / email_language / email_warnings to each contact."""
    if not contacts:
        return []

    eligible = [c for c in contacts if c.get("trojan_horse") and not c.get("trojan_horse_error")]
    skipped = [c for c in contacts if c not in eligible]

    raw = llm_client.generate_batch(
        system_prompt=_SYSTEM_PROMPT,
        items=eligible,
        template_fn=_template,
        batch_size=BATCH_SIZE,
        temperature=0.6,
    )

    by_id = {r.get("id"): r for r in raw if isinstance(r, dict) and r.get("id")}

    out = []
    for c in eligible:
        result = by_id.get(c["id"], {})
        merged = dict(c)
        if "error" in result and not result.get("body"):
            merged["email_error"] = result["error"]
            merged["email_subject"] = ""
            merged["email_body"] = ""
            merged["email_language"] = c.get("language") or _detect_language(c.get("country"))
            merged["email_warnings"] = ["generation failed"]
        else:
            body = result.get("body", "") or ""
            merged["email_subject"] = result.get("subject", "") or ""
            merged["email_body"] = body
            merged["email_language"] = result.get("language") or c.get("language") or _detect_language(c.get("country"))
            merged["email_warnings"] = validate_body(body, sender_first_name=DEFAULT_SENDER_FIRST_NAME)
        out.append(merged)

    # Carry through skipped contacts unchanged so callers don't lose them.
    for c in skipped:
        merged = dict(c)
        merged["email_subject"] = ""
        merged["email_body"] = ""
        merged["email_language"] = c.get("language") or _detect_language(c.get("country"))
        merged["email_warnings"] = ["skipped — no trojan horse inputs"]
        out.append(merged)

    return out
