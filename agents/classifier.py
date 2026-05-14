"""
Classifier agent — assigns each contact a tier (1-4), human-readable label,
recommended outreach approach, and a deterministic priority score.

Logic is rule-based (no LLM). The reference rules live in
data/prompts/classifier_system.md and are mirrored here.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "data" / "prompts" / "classifier_system.md"

POSITIVE_TERMS = ("good", "excellent", "great", "strong")

TIER_LABELS = {
    1: "Active Partner",
    2: "Past Partner",
    3: "Known Entity, New Contact",
    4: "Cold Prospect",
}

OUTREACH_APPROACH = {
    1: "Warm — reference shared project experience directly.",
    2: "Re-engagement — checking-in tone, reference past collaboration.",
    3: "Semi-warm — reference institutional relationship, brief introduction.",
    4: "Value-based — reference trigger event or sector pain point.",
}

RESEARCH_ENTITY_TERMS = (
    "university", "universitat", "universidad", "universita",
    "institut", "institute", "research", "center", "centre",
)


def _load_reference() -> str:
    """Loaded once for transparency / future LLM use; not parsed."""
    if PROMPT_FILE.exists():
        return PROMPT_FILE.read_text(encoding="utf-8")
    return ""


_REFERENCE_TEXT = _load_reference()


def _is_positive(rq: str | None) -> bool:
    if not rq:
        return False
    return any(term in rq.lower() for term in POSITIVE_TERMS)


def _priority_score(tier: int, contact: dict) -> int:
    base = {1: 7, 2: 5, 3: 4, 4: 2}.get(tier, 4)
    score = base
    role_text = " ".join([
        str(contact.get("their_role") or ""),
        str(contact.get("contact_role") or ""),
    ]).lower()
    if "coordinator" in role_text:
        score += 2
    if "wp leader" in role_text or "work package leader" in role_text:
        score += 1
    entity = str(contact.get("entity_name") or "").lower()
    if any(term in entity for term in RESEARCH_ENTITY_TERMS):
        score += 1
    return max(1, min(10, score))


def _resolve_tier(contact: dict) -> int:
    source = (contact.get("source") or "").strip().lower()
    rq = contact.get("relationship_quality") or ""

    if source == "partner_excel":
        return 1 if _is_positive(rq) else 2
    if source == "boss_excel":
        return 3
    if source in ("apollo", "cordis"):
        return 4
    # manual / unknown → fall back on relationship signal if present, else cold
    if _is_positive(rq):
        return 1
    return 4


def classify_contact(contact: dict) -> dict:
    """Return a copy of `contact` with tier, tier_label, outreach_approach, priority_score."""
    enriched = dict(contact)
    tier = _resolve_tier(enriched)
    enriched["tier"] = tier
    enriched["tier_label"] = TIER_LABELS[tier]
    enriched["outreach_approach"] = OUTREACH_APPROACH[tier]
    enriched["priority_score"] = _priority_score(tier, enriched)
    return enriched


def classify_batch(contacts: list[dict]) -> list[dict]:
    return [classify_contact(c) for c in contacts]
