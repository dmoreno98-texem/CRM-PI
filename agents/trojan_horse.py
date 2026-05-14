"""
Trojan Horse agent — generates the 8 strategic outreach inputs per contact.

Loads its system prompt from data/prompts/trojan_horse_system.md.
Calls skills.llm_client.generate_batch with batch_size=3.
"""

from __future__ import annotations

import json
from pathlib import Path

from skills import llm_client

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "data" / "prompts" / "trojan_horse_system.md"

BATCH_SIZE = 3


def _load_system_prompt() -> str:
    if not PROMPT_FILE.exists():
        raise FileNotFoundError(f"missing system prompt: {PROMPT_FILE}")
    return PROMPT_FILE.read_text(encoding="utf-8")


_SYSTEM_PROMPT = _load_system_prompt()


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _summary(contact: dict) -> dict:
    """Project the fields the model needs into a compact dict."""
    return {
        "id": contact.get("id"),
        "tier": contact.get("tier"),
        "tier_label": contact.get("tier_label"),
        "is_proposal_only": contact.get("is_proposal_only", False),
        "entity_name": contact.get("entity_name"),
        "short_name": contact.get("short_name"),
        "country": contact.get("country"),
        "contact_name": contact.get("contact_name"),
        "contact_role": contact.get("contact_role"),
        "project": contact.get("project"),
        "our_role": contact.get("our_role"),
        "their_role": contact.get("their_role"),
        "relationship_quality": contact.get("relationship_quality"),
    }


def _template(batch: list[dict]) -> str:
    return (
        "Generate 8 inputs for each of these contacts. Return JSON array only.\n\n"
        + json.dumps([_summary(c) for c in batch], ensure_ascii=False, indent=2)
    )


def _ensure_id(contact: dict) -> str:
    """Use the existing id if present; otherwise synthesize one for matching."""
    if contact.get("id"):
        return contact["id"]
    short = (contact.get("short_name") or contact.get("entity_name") or "X").upper().replace(" ", "_")[:24]
    project = (contact.get("project") or "X").upper().replace(" ", "_")[:16]
    contact_id = f"{project}_{short}_{contact.get('contact_name', '')[:12].upper().replace(' ', '_')}"
    contact["id"] = contact_id
    return contact_id


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def generate_trojan_horse(contact: dict) -> dict:
    """Run the model on a single contact (still uses the batch helper, batch of 1)."""
    return generate_batch([contact])[0]


def generate_batch(contacts: list[dict]) -> list[dict]:
    """Add the 8 trojan-horse inputs to each contact. Returns enriched copies."""
    if not contacts:
        return []
    enriched = []
    for c in contacts:
        c = dict(c)
        _ensure_id(c)
        enriched.append(c)

    raw = llm_client.generate_batch(
        system_prompt=_SYSTEM_PROMPT,
        items=enriched,
        template_fn=_template,
        batch_size=BATCH_SIZE,
        temperature=0.5,
    )

    by_id = {r.get("id"): r for r in raw if isinstance(r, dict) and r.get("id")}

    out = []
    for c in enriched:
        result = by_id.get(c["id"], {})
        merged = dict(c)
        if "error" in result and not result.get("company"):
            merged["trojan_horse_error"] = result["error"]
        else:
            for key in ("company", "niche", "pain_point", "trojan_horse",
                        "concrete_benefit", "social_proof",
                        "contact_excuse", "cta_schedule"):
                merged[key] = result.get(key)
        out.append(merged)
    return out
