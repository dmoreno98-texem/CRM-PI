"""
Module 3 — Email Drafter.

Combines classified_contacts.json with outreach_inputs.json and asks Claude to
draft emails following the mandatory 4-phase framework:
  Phase 1 — Opening (break inertia, never "How are you")
  Phase 2 — Context + authority (homework + experience, not bragging)
  Phase 3 — Trojan horse (gift, not pitch)
  Phase 4 — CTA (15-minute meeting, concrete time)

Calls are batched to manage cost. Output: final_emails.json.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from anthropic import Anthropic

ROOT = Path(__file__).parent
CLASSIFIED_JSON = ROOT / "classified_contacts.json"
INPUTS_JSON = ROOT / "outreach_inputs.json"
OUTPUT_JSON = ROOT / "final_emails.json"

MODEL = "claude-sonnet-4-5"
BATCH_SIZE = 4
MAX_OUTPUT_TOKENS = 4000

# Sender identity — used in the sign-off block.
SENDER_FIRST_NAME = "Diego"
SENDER_TITLE = "EU R&D Project Manager"
COMPANY_TAGLINE = "10+ years in EU project management — from GA signing to final deliverables and audits."

load_dotenv(ROOT / ".env")
_API_KEY = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
_client: Anthropic | None = None


def _client_lazy() -> Anthropic:
    global _client
    if _client is None:
        if not _API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY missing in .env")
        _client = Anthropic(api_key=_API_KEY)
    return _client


SYSTEM_PROMPT = f"""You draft 1:1 outreach emails for an EU R&D project management consultancy. Each email follows a strict 4-phase structure.

THE STRUCTURE (in order, each phase contributes the indicated number of sentences)

PHASE 1 — Opening (1-2 sentences). Break inertia. NEVER start with "How are you" or self-introduction.
  WARM (Tier 1-2): "Hi [first name], it's been a while since [project]. Wanted to share something I think will be useful."
  COLD (Tier 3-4): "Hi [first name], I know you weren't expecting my message. 30 seconds to see if it makes sense to talk."

PHASE 2 — Context + authority (2-3 sentences). Show you've done your homework. Reference SPECIFIC project, entity, or situation. Demonstrate authority through experience, not by listing services.
  WARM example: "After our work on [project], where we [specific aspect of our role], we've spotted patterns in similar projects you should know about."
  COLD example: "I noticed [specific trigger]. We work with similar entities in [their sector] facing [pain point]."

PHASE 3 — Trojan horse (2-3 sentences). Offer the deliverable as a GIFT, not a sales ask. Do NOT pitch the service. Do NOT ask for a demo.
  Pattern: "We've prepared [trojan horse] showing [concrete benefit]. Specific to your situation in [project/entity]."

PHASE 4 — CTA (1-2 sentences). Sell the MEETING, not the service. Ask for 15 minutes only. Concrete time proposal.
  Pattern: "Would 15 minutes this week work to walk through it together? I can adapt the [deliverable] based on what you tell me about your current situation."

HARD CONSTRAINTS
- Subject line: short, specific, curiosity-generating. Reference their project or entity. NEVER generic ("EU project management services" is forbidden).
- Total body length: 150-200 words MAX. Short paragraphs. Mobile-readable.
- Tone: peer-to-peer. Professional but not corporate. Knowledgeable colleague, not vendor.
- NO bullet points in the body.
- NO listing features or services.
- Use only the recipient's first name in the greeting (strip "Dr.", "Prof.", "Mr.", "Mrs.", "Ms.").
- Sign-off — write it EXACTLY as follows, in the email's language (translate the title and tagline):
    Best regards,
    {SENDER_FIRST_NAME}
    {SENDER_TITLE}
    {COMPANY_TAGLINE}
- LANGUAGE: write subject + body + sign-off entirely in the contact's language. Allowed values: ES, EN, IT, DE, FR, PT. Do NOT mix languages.
- If is_proposal_only=true, frame around proposal preparation experience and what we've learned for the NEXT proposal — NOT around running the project.
- Do NOT mention the sender's name "{SENDER_FIRST_NAME}" inside the body. It belongs only in the sign-off.

OUTPUT FORMAT
Return ONE JSON array, one object per input contact, in the SAME ORDER. Each object:
{{
  "id": "<copy from input>",
  "subject": "<localized subject>",
  "body": "<localized body, paragraphs separated by \\n\\n, ending with the localized sign-off>",
  "language": "<ES|EN|IT|DE|FR|PT>"
}}

NO commentary. NO markdown fences. Pure JSON."""


def _first_name(full: str) -> str:
    if not full:
        return ""
    cleaned = re.sub(r"^(dr\.?|prof\.?|mr\.?|mrs\.?|ms\.?)\s+", "", full.strip(), flags=re.I)
    return cleaned.split()[0] if cleaned else full


def _merged_record(contact: dict, inputs: dict) -> dict:
    return {
        "id": contact["id"],
        "tier": contact["tier"],
        "tier_label": contact["tier_label"],
        "language": contact.get("language", "EN"),
        "is_proposal_only": contact.get("is_proposal_only", False),
        "entity_name": contact.get("entity_name"),
        "short_name": contact.get("short_name"),
        "country": contact.get("country"),
        "contact_first_name": _first_name(contact.get("contact_name", "")),
        "contact_full_name": contact.get("contact_name"),
        "contact_role": contact.get("contact_role"),
        "their_role": contact.get("their_role"),
        "project": contact.get("project"),
        "relationship_quality": contact.get("relationship_quality"),
        "trojan_horse_inputs": {
            "company": inputs.get("company"),
            "niche": inputs.get("niche"),
            "pain_point": inputs.get("pain_point"),
            "trojan_horse": inputs.get("trojan_horse"),
            "concrete_benefit": inputs.get("concrete_benefit"),
            "social_proof": inputs.get("social_proof"),
            "contact_excuse": inputs.get("contact_excuse"),
            "cta_schedule": inputs.get("cta_schedule"),
        },
    }


def _parse_json_array(text: str) -> list[dict]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _call_with_retry(system: str, user: str, max_attempts: int = 3) -> str:
    last: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = _client_lazy().messages.create(
                model=MODEL,
                max_tokens=MAX_OUTPUT_TOKENS,
                temperature=0.6,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            return "".join(b.text for b in resp.content if hasattr(b, "text"))
        except Exception as e:
            last = e
            if attempt < max_attempts:
                time.sleep(2 * attempt)
    raise RuntimeError(f"API call failed after {max_attempts} attempts: {last}")


def draft_emails(contacts: list[dict], inputs_by_id: dict) -> list[dict]:
    eligible: list[dict] = []
    for c in contacts:
        if c.get("status") != "ready":
            continue
        ip = inputs_by_id.get(c["id"])
        if not ip or "error" in ip:
            continue
        eligible.append(c)

    print(f"  Drafting emails for {len(eligible)} contacts (batch size {BATCH_SIZE})")
    drafts: list[dict] = []
    batches = [eligible[i:i + BATCH_SIZE] for i in range(0, len(eligible), BATCH_SIZE)]
    for i, batch in enumerate(batches, 1):
        merged = [_merged_record(c, inputs_by_id[c["id"]]) for c in batch]
        ids = ", ".join(c["id"] for c in batch)
        print(f"    Batch {i}/{len(batches)} ({len(batch)} contacts): {ids}")
        user_prompt = (
            "Draft emails for these contacts. Return JSON array only.\n\n"
            + json.dumps(merged, ensure_ascii=False, indent=2)
        )
        try:
            text = _call_with_retry(SYSTEM_PROMPT, user_prompt)
            parsed = _parse_json_array(text)
            by_id = {p.get("id"): p for p in parsed if isinstance(p, dict)}
            for c in batch:
                out = by_id.get(c["id"])
                if out:
                    drafts.append(out)
                else:
                    print(f"      ! model returned no entry for {c['id']}")
                    drafts.append({"id": c["id"], "error": "no entry returned"})
        except Exception as e:
            print(f"      ! batch {i} failed: {e}")
            for c in batch:
                drafts.append({"id": c["id"], "error": str(e)})
    return drafts


def run() -> list[dict]:
    if not CLASSIFIED_JSON.exists():
        raise FileNotFoundError("classified_contacts.json missing — run contact_classifier first")
    if not INPUTS_JSON.exists():
        raise FileNotFoundError("outreach_inputs.json missing — run trojan_horse_generator first")
    contacts = json.loads(CLASSIFIED_JSON.read_text(encoding="utf-8"))
    inputs = json.loads(INPUTS_JSON.read_text(encoding="utf-8"))
    inputs_by_id = {x.get("id"): x for x in inputs if x.get("id")}
    drafts = draft_emails(contacts, inputs_by_id)
    OUTPUT_JSON.write_text(json.dumps(drafts, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Wrote {OUTPUT_JSON.name}")
    return drafts


if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        print(f"FATAL: {e}", file=sys.stderr)
        sys.exit(1)
