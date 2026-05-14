"""
EmailFramework — enforces the mandatory 4-phase outreach structure.

Language policy: ES (Spain only) or EN (every other country). No exceptions.

generate_email(tier, contact_data, trojan_horse_inputs) returns:
  {
    "subject":  "<localized subject>",
    "body":     "<localized body, paragraphs separated by \\n\\n, ending with sign-off>",
    "language": "<ES|EN>",
    "warnings": ["..."]   # post-validation warnings (length, bullets, sender name leakage)
  }
"""

from __future__ import annotations

import json
import re
import unicodedata

from . import llm_client

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Language policy: Spanish only for Spain, English for every other country.
LANGUAGE_BY_COUNTRY = {
    "SPAIN": "ES",
    "ESPANA": "ES",
    "ESPAÑA": "ES",
    "ES": "ES",
}


def language_for_country(country: str | None) -> str:
    """Return 'ES' for Spain, 'EN' for any other country (or unknown)."""
    if not country:
        return "EN"
    key = "".join(
        c for c in unicodedata.normalize("NFKD", str(country))
        if not unicodedata.combining(c)
    ).strip().upper()
    return LANGUAGE_BY_COUNTRY.get(key, "EN")

TIER_LABELS = {
    1: "Active Partner — currently working together or recently ended",
    2: "Past Partner — worked together, project ended or relationship neutral",
    3: "Known Entity, New Contact — institution known, person new",
    4: "Cold Prospect — no prior relationship",
}

DEFAULT_SENDER_FIRST_NAME = "Diego"
DEFAULT_COMPANY_NAME = "artica+i"
DEFAULT_SENDER_TITLE_EN = f"EU R&D Project Manager · {DEFAULT_COMPANY_NAME}"
DEFAULT_SENDER_TITLE_ES = f"Gestor de Proyectos Europeos de I+D · {DEFAULT_COMPANY_NAME}"
DEFAULT_SENDER_TITLE = DEFAULT_SENDER_TITLE_EN  # legacy fallback
DEFAULT_COMPANY_TAGLINE_EN = (
    "10+ years in EU project management — from GA signing to final deliverables and audits."
)
DEFAULT_COMPANY_TAGLINE_ES = (
    "10+ años en gestión de proyectos europeos — desde la firma del GA hasta entregables finales y auditorías."
)
DEFAULT_COMPANY_TAGLINE = DEFAULT_COMPANY_TAGLINE_EN  # legacy fallback


def sender_block_for(language: str) -> tuple[str, str]:
    """Return (title, tagline) for the given language."""
    if (language or "").upper() == "ES":
        return DEFAULT_SENDER_TITLE_ES, DEFAULT_COMPANY_TAGLINE_ES
    return DEFAULT_SENDER_TITLE_EN, DEFAULT_COMPANY_TAGLINE_EN

WORD_MIN = 150
WORD_MAX = 200

BULLET_PATTERN = re.compile(r"^\s*([-*•·]|\d+[.)])\s+", re.MULTILINE)


# ---------------------------------------------------------------------------
# Public validators (also used by agents/messenger.py for pipeline-mode drafts)
# ---------------------------------------------------------------------------


def validate_body(body: str, sender_first_name: str = "Diego") -> list[str]:
    """Return a list of warnings about the body. Empty list = clean."""
    warnings: list[str] = []
    if not body:
        return ["empty body"]

    word_count = len(re.findall(r"\b\w+\b", body))
    if word_count < WORD_MIN:
        warnings.append(f"body shorter than {WORD_MIN} words ({word_count})")
    elif word_count > WORD_MAX:
        warnings.append(f"body longer than {WORD_MAX} words ({word_count})")

    if BULLET_PATTERN.search(body):
        warnings.append("body contains bullet/numbered list lines — must be plain prose")

    sender_hits = len(re.findall(rf"\b{re.escape(sender_first_name)}\b", body))
    if sender_hits == 0:
        warnings.append(f"sender name '{sender_first_name}' not found in sign-off")
    elif sender_hits > 1:
        warnings.append(
            f"sender name '{sender_first_name}' appears {sender_hits}x — should only be in sign-off"
        )
    return warnings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _detect_language(country: str | None) -> str:
    return language_for_country(country)


def _first_name(full: str | None) -> str:
    if not full:
        return ""
    cleaned = re.sub(r"^(dr\.?|prof\.?|mr\.?|mrs\.?|ms\.?)\s+", "", full.strip(), flags=re.I)
    return cleaned.split()[0] if cleaned else full


# ---------------------------------------------------------------------------
# Prompt template — kept as a plain string with sentinels (no .format() to
# avoid escaping the JSON-schema braces).
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You draft 1:1 outreach emails for an EU R&D project management consultancy. Each email follows a strict 4-phase structure. NO exceptions.

PHASE 1 — Opening (1-2 sentences). Break inertia. NEVER start with "How are you" or self-introduction.
  WARM (Tier 1-2): "Hi [first name], it's been a while since [project]. Wanted to share something I think will be useful."
  COLD (Tier 3-4): "Hi [first name], I know you weren't expecting my message. 30 seconds to see if it makes sense."

PHASE 2 — Context + authority (2-3 sentences). Show homework. Reference the SPECIFIC project, entity, or situation. Authority through experience, not bragging.

PHASE 3 — Trojan horse (2-3 sentences). Offer the deliverable as a GIFT. NOT a demo, NOT a pitch. Pattern: "We've prepared [trojan horse] showing [concrete benefit]. Specific to your situation in [project/entity]."

PHASE 4 — CTA (1-2 sentences). Sell the MEETING, 15 minutes only. Concrete time proposal.

HARD RULES
- Subject: short, specific, curiosity-generating. Reference their project or entity. NEVER generic.
- Body length: 150-200 words MAX. Short paragraphs. Mobile-readable.
- Tone: peer-to-peer. Professional but not corporate.
- NO bullet points or numbered lists in the body.
- NO listing features or services.
- Use only the recipient's first name in the greeting (strip "Dr.", "Prof.").
- Sign-off — write EXACTLY this block at the end of the body:
    __SIGNOFF_BLOCK__
- LANGUAGE: write subject + body + sign-off entirely in __TARGET_LANGUAGE__. Allowed values: ES (Spanish, Spain only) or EN (English, every other country). Do NOT mix languages.
- Do NOT mention "__SENDER_NAME__" inside the body — only in the sign-off.
- If is_proposal_only=true, frame around proposal preparation experience and lessons for their NEXT proposal — NOT implementation.

OUTPUT FORMAT
Return a single JSON object only (no array, no commentary):
{
  "subject":  "<localized subject>",
  "body":     "<localized body, paragraphs separated by \\n\\n, ending with the sign-off block>",
  "language": "__TARGET_LANGUAGE__"
}"""


def _render_system_prompt(target_language: str, sender_name: str, sender_title: str, company_tagline: str) -> str:
    if (target_language or "").upper() == "ES":
        signoff_block = (
            f"Un saludo,\n{sender_name}\n{sender_title}\n{company_tagline}"
        )
    else:
        signoff_block = (
            f"Best regards,\n{sender_name}\n{sender_title}\n{company_tagline}"
        )
    return (
        _SYSTEM_PROMPT
        .replace("__TARGET_LANGUAGE__", target_language)
        .replace("__SENDER_NAME__", sender_name)
        .replace("__SIGNOFF_BLOCK__", signoff_block)
    )


# ---------------------------------------------------------------------------
# Class
# ---------------------------------------------------------------------------


class EmailFramework:
    """Stateless drafter. Holds sender identity used in the sign-off."""

    def __init__(
        self,
        sender_first_name: str = DEFAULT_SENDER_FIRST_NAME,
        sender_title: str | None = None,
        company_tagline: str | None = None,
    ):
        self.sender_first_name = sender_first_name
        # When None, sign-off is resolved per-call from the contact's language.
        self.sender_title = sender_title
        self.company_tagline = company_tagline

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate(self, body: str) -> list[str]:
        return validate_body(body, sender_first_name=self.sender_first_name)

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def generate_email(
        self,
        tier: int,
        contact_data: dict,
        trojan_horse_inputs: dict,
    ) -> dict:
        target_language = (
            contact_data.get("language")
            or _detect_language(contact_data.get("country"))
        )
        # Resolve sign-off block per-language unless explicit overrides were set.
        title, tagline = sender_block_for(target_language)
        sender_title = self.sender_title or title
        company_tagline = self.company_tagline or tagline
        system_prompt = _render_system_prompt(
            target_language=target_language,
            sender_name=self.sender_first_name,
            sender_title=sender_title,
            company_tagline=company_tagline,
        )

        user_payload = {
            "tier": tier,
            "tier_label": TIER_LABELS.get(tier, "Unknown"),
            "language": target_language,
            "contact_first_name": _first_name(contact_data.get("contact_name")),
            "contact_full_name": contact_data.get("contact_name"),
            "contact_role": contact_data.get("contact_role"),
            "entity_name": contact_data.get("entity_name"),
            "short_name": contact_data.get("short_name"),
            "country": contact_data.get("country"),
            "project": contact_data.get("project"),
            "their_role": contact_data.get("their_role"),
            "is_proposal_only": contact_data.get("is_proposal_only", False),
            "relationship_quality": contact_data.get("relationship_quality"),
            "trojan_horse_inputs": trojan_horse_inputs,
        }
        user_message = (
            "Draft email for this contact. Return JSON object only.\n\n"
            + json.dumps(user_payload, ensure_ascii=False, indent=2)
        )

        result = llm_client.generate_json(system_prompt, user_message, temperature=0.6)
        if not isinstance(result, dict):
            raise ValueError(f"expected JSON object from model, got {type(result).__name__}")

        body = result.get("body", "") or ""
        result["warnings"] = self._validate(body)
        result.setdefault("language", target_language)
        result.setdefault("subject", "")
        return result
