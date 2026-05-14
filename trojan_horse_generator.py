"""
Module 2 — Trojan Horse Generator.

For each "ready" contact in classified_contacts.json, asks Claude to produce
the eight strategic inputs that feed the email drafter:

  1. company           7. contact_excuse
  2. niche             8. cta_schedule
  3. pain_point
  4. trojan_horse
  5. concrete_benefit
  6. social_proof

Calls are batched (BATCH_SIZE contacts per API call) to manage cost.
Outputs to outreach_inputs.json.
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
INPUT_JSON = ROOT / "classified_contacts.json"
OUTPUT_JSON = ROOT / "outreach_inputs.json"

MODEL = "claude-sonnet-4-5"
BATCH_SIZE = 4
MAX_OUTPUT_TOKENS = 4000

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


SYSTEM_PROMPT = """You generate strategic outreach inputs for an EU R&D project management consultancy reaching out to former project partners and qualified prospects.

THE CONSULTANCY (sender)
- 10+ years managing EU-funded projects from Grant Agreement signing through final deliverables and audits.
- Programmes: Horizon Europe, H2020, PRIMA, Interreg, EIC.
- Tooling: Funding & Tenders Portal, SyGMa, ECAS expert.
- Engagement: full project management OR hourly packages.
- Typical deal size: €10K+.

YOUR JOB
For every contact in the input array, produce 8 concrete inputs. Specificity beats vagueness — references must tie to that contact's entity, project and role.

INPUTS PER CONTACT
1. company          — Entity name + 1-line description tailored to what they actually do.
2. niche            — Their specific research area or sector (infer from project + entity type).
3. pain_point       — A concrete operational problem tied to their role and project stage. Examples: financial reporting accuracy at periodic review, deliverable deadline pressure, consortium coordination overhead, audit preparedness, evolving F&T Portal compliance, KPI evidence collection, resubmission timeline pressure.
4. trojan_horse     — A tangible, specific, FREE deliverable we hand over up front. Demonstrates expertise, sparks curiosity, removes the pain. Models:
                      - "compliance risk map for [project] tied to current reporting timeline"
                      - "deliverables checklist for next reporting period with common pitfalls we've seen on similar projects"
                      - "financial justification diagnostic — areas where similar entities faced audit findings"
                      - "consortium coordination assessment vs. best practices we've implemented across 50+ projects"
                      Always tie to THIS contact's project / role.
5. concrete_benefit — A specific outcome they get from the 15-minute call. Not vague.
6. social_proof     — Reference to similar entities/projects we've helped. Credible, can be generic-but-specific (e.g. "another HE consortium led by a Spanish university").
7. contact_excuse   — Why we're reaching out NOW.
                      Tier 1-2 (warm) → reference shared project history.
                      Tier 3-4 (cold) → reference a trigger event or their current situation.
8. cta_schedule     — Concrete proposal: 15 minutes this week or next.

CRITICAL RULES
- If is_proposal_only=true, the project may NOT have been funded. Frame around proposal preparation experience and the lessons that apply to their NEXT proposal — NOT implementation.
- Tailor inputs to entity type (university vs SME vs RTO vs NGO vs ministry).
- All 8 inputs must be specific to the contact. Generic answers are not acceptable.
- Inputs are written in ENGLISH (internal scaffolding — the email drafter handles translation).

OUTPUT FORMAT
ONE JSON array, same length and order as the input. Each object:
{
  "id": "<copy from input>",
  "company": "...",
  "niche": "...",
  "pain_point": "...",
  "trojan_horse": "...",
  "concrete_benefit": "...",
  "social_proof": "...",
  "contact_excuse": "...",
  "cta_schedule": "..."
}

NO commentary. NO markdown fences. Pure JSON."""


def _summary(contact: dict) -> dict:
    return {
        "id": contact["id"],
        "tier": contact["tier"],
        "tier_label": contact["tier_label"],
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
                temperature=0.5,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            return "".join(b.text for b in resp.content if hasattr(b, "text"))
        except Exception as e:
            last = e
            if attempt < max_attempts:
                time.sleep(2 * attempt)
    raise RuntimeError(f"API call failed after {max_attempts} attempts: {last}")


def generate_inputs(contacts: list[dict]) -> list[dict]:
    """Generate inputs for every contact whose status is 'ready'. Skips others."""
    ready = [c for c in contacts if c.get("status") == "ready"]
    print(f"  Generating Trojan Horse inputs for {len(ready)} ready contacts (batch size {BATCH_SIZE})")

    out: list[dict] = []
    batches = [ready[i:i + BATCH_SIZE] for i in range(0, len(ready), BATCH_SIZE)]
    for i, batch in enumerate(batches, 1):
        ids = ", ".join(c["id"] for c in batch)
        print(f"    Batch {i}/{len(batches)} ({len(batch)} contacts): {ids}")
        user_prompt = (
            "Generate inputs for these contacts. Return JSON array only.\n\n"
            + json.dumps([_summary(c) for c in batch], ensure_ascii=False, indent=2)
        )
        try:
            text = _call_with_retry(SYSTEM_PROMPT, user_prompt)
            parsed = _parse_json_array(text)
            by_id = {p.get("id"): p for p in parsed if isinstance(p, dict)}
            for c in batch:
                entry = by_id.get(c["id"])
                if entry:
                    out.append(entry)
                else:
                    print(f"      ! model returned no entry for {c['id']}")
                    out.append({"id": c["id"], "error": "no entry returned"})
        except Exception as e:
            print(f"      ! batch {i} failed: {e}")
            for c in batch:
                out.append({"id": c["id"], "error": str(e)})
    return out


def run() -> list[dict]:
    if not INPUT_JSON.exists():
        raise FileNotFoundError(f"{INPUT_JSON.name} missing — run contact_classifier first")
    contacts = json.loads(INPUT_JSON.read_text(encoding="utf-8"))
    inputs = generate_inputs(contacts)
    OUTPUT_JSON.write_text(json.dumps(inputs, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Wrote {OUTPUT_JSON.name}")
    return inputs


if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        print(f"FATAL: {e}", file=sys.stderr)
        sys.exit(1)
