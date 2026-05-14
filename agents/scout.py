"""
Scout agent — lightweight market intelligence for the demo.

Given an entity name (and optional country), returns what Claude can infer
about the entity's EU project history, role, and any trigger events worth
referencing in outreach.

NOTE
----
This is a demo-grade implementation. It does NOT call CORDIS directly and does
NOT use a web-search tool — it uses the model's own training-data knowledge.
Output should be treated as a starting hypothesis to verify, not as fact.
A future version will integrate the CORDIS API and a real web-search tool.
"""

from __future__ import annotations

from skills import llm_client

SYSTEM_PROMPT = """You are an EU R&D market intelligence analyst. Given the name of a research entity (university, research centre, SME, NGO, or ministry) and optionally its country, you return what you know about their participation in EU-funded projects (Horizon Europe, H2020, FP7, PRIMA, Interreg, EIC, LIFE, Erasmus+, Digital Europe).

Be honest about uncertainty. If you don't know, say so — do not fabricate project names, budgets, or dates.

Return strict JSON with this shape:
{
  "entity_summary": "<1-2 sentence description of what the entity does and its profile>",
  "project_history": [
    {
      "name": "<project acronym or short name>",
      "programme": "<Horizon Europe | H2020 | FP7 | PRIMA | Interreg | EIC | LIFE | Erasmus+ | Digital Europe | unknown>",
      "role": "<coordinator | partner | unknown>",
      "topic": "<short description of the project topic>",
      "timeline": "<years if known, e.g. '2021-2024', else 'unknown'>",
      "budget_eur": "<rough total budget if known, else 'unknown'>",
      "confidence": "<high | medium | low>"
    }
  ],
  "trigger_events": ["<recent news, calls, deadlines, or hiring signals worth referencing — empty list if none known>"],
  "ideal_client_signals": ["<which ICP signals from CLAUDE.md apply, e.g. 'first-time coordinator', 'multiple active projects', 'limited admin staff'>"],
  "confidence_notes": "<one sentence on overall confidence and what would need verification>"
}

If you have no useful information at all, return all fields with empty strings/arrays and set confidence_notes accordingly. Never invent project acronyms."""


def research_entity(entity_name: str, country: str | None = None) -> dict:
    """Return a dict with entity_summary, project_history, trigger_events, ideal_client_signals, confidence_notes."""
    if not entity_name:
        raise ValueError("entity_name is required")
    user_message = (
        f"Entity: {entity_name}\n"
        f"Country: {country or 'unknown'}\n\n"
        "Return JSON only."
    )
    result = llm_client.generate_json(SYSTEM_PROMPT, user_message, temperature=0.3)
    if not isinstance(result, dict):
        return {
            "entity_summary": "",
            "project_history": [],
            "trigger_events": [],
            "ideal_client_signals": [],
            "confidence_notes": f"unexpected response type: {type(result).__name__}",
        }
    # Backfill missing fields with safe defaults.
    result.setdefault("entity_summary", "")
    result.setdefault("project_history", [])
    result.setdefault("trigger_events", [])
    result.setdefault("ideal_client_signals", [])
    result.setdefault("confidence_notes", "")
    return result


DISCOVERY_SYSTEM_PROMPT = """You help an EU R&D project management consultancy build a target list. Given criteria (entity type, country, sector), you return 5-8 specific real-world entities that fit the profile and are plausible participants in EU-funded research programmes (Horizon Europe, H2020, PRIMA, Interreg, EIC).

Be honest. Only return entities you actually know exist. Do not invent organizations. If you can't reach 8, return fewer — quality beats quantity.

Return strict JSON of this shape:
{
  "entities": [
    {
      "name": "<official entity name>",
      "short_name": "<acronym or common short name, empty string if none>",
      "country": "<country>",
      "type": "<University | Research Center | SME/Startup | Large Company | Public Body | NGO>",
      "sector": "<short description of their primary research domain>",
      "why_relevant": "<1 sentence on why they fit the criteria>",
      "known_eu_projects": ["<project acronym if known, can be empty>"],
      "confidence": "<high | medium | low>"
    }
  ],
  "search_notes": "<one sentence on how confident you are overall and what to verify>"
}"""


def discover_entities(
    *,
    entity_type: str | None = None,
    country: str | None = None,
    sector: str | None = None,
) -> dict:
    """
    Find candidate entities matching the supplied criteria. At least one of
    `entity_type`, `country`, or `sector` must be provided.
    """
    if not any([entity_type, country, sector]):
        raise ValueError("supply at least one of entity_type, country, sector")
    criteria_lines = []
    if entity_type:
        criteria_lines.append(f"Entity type: {entity_type}")
    if country:
        criteria_lines.append(f"Country: {country}")
    if sector:
        criteria_lines.append(f"Sector / research area: {sector}")
    user_message = (
        "Find 5-8 entities matching these criteria:\n"
        + "\n".join(criteria_lines)
        + "\n\nReturn JSON only."
    )
    result = llm_client.generate_json(DISCOVERY_SYSTEM_PROMPT, user_message, temperature=0.4)
    if not isinstance(result, dict):
        return {"entities": [], "search_notes": f"unexpected response: {type(result).__name__}"}
    result.setdefault("entities", [])
    result.setdefault("search_notes", "")
    # Ensure required fields exist on each entity
    for e in result["entities"]:
        e.setdefault("name", "")
        e.setdefault("short_name", "")
        e.setdefault("country", country or "")
        e.setdefault("type", entity_type or "")
        e.setdefault("sector", sector or "")
        e.setdefault("why_relevant", "")
        e.setdefault("known_eu_projects", [])
        e.setdefault("confidence", "medium")
    return result


UNIFIED_DISCOVERY_SYSTEM_PROMPT = """You help an EU R&D project management consultancy build a target list. The user gives you a combination of search criteria (entity name, entity type, country, sector / research area). Your job is to return real-world entities that satisfy EVERY criterion simultaneously.

STRICT RULES — do not violate any of these:

1. Return ONLY entities that match ALL of the criteria simultaneously. Every result must satisfy every criterion listed below. If an entity does not match even one criterion, do NOT include it.
2. Quality and accuracy beat quantity. If you cannot find the requested number of entities matching all criteria, return fewer — even zero is acceptable.
3. Do NOT pad the list with partial matches, "loosely related" entities, or entities from other countries / sectors / types. A partial match is a wrong answer.
4. Only return entities you actually know exist. Never invent organisations, acronyms, or project codes.
5. If a country was given, every result must be physically headquartered in that country (not "operating in" — headquartered there).
6. If an entity type was given, every result must clearly belong to that type. Examples: a "University" must be a degree-awarding HEI; a "Research Center" must be a non-university public/private research institute; an "SME/Startup" must be a small/medium for-profit company; a "Large Company" must be a >250-employee corporation; a "Public Body" must be a government or EU body; an "NGO" must be a registered non-profit.
7. If a sector / research area was given, the entity's primary research focus (or a clearly named department / unit) must be in that domain.
8. If an exact entity name is given, include it as the first result (with confidence: high) and then add OTHER entities matching the remaining criteria — do not duplicate or invent variants.

Return strict JSON of this shape:
{
  "entities": [
    {
      "name": "<official entity name>",
      "short_name": "<acronym or common short name, empty string if none>",
      "country": "<country — exact match to the requested country if one was given>",
      "type": "<University | Research Center | SME/Startup | Large Company | Public Body | NGO — exact match to the requested type if one was given>",
      "sector": "<short description of their primary research domain — must include the requested sector keyword if one was given>",
      "why_relevant": "<1 sentence explaining how this entity satisfies EVERY supplied criterion>",
      "known_eu_projects": ["<project acronym if known, can be empty>"],
      "confidence": "<high | medium | low>"
    }
  ],
  "search_notes": "<one sentence on overall confidence and any criterion that was hard to verify>"
}

If no real entity satisfies every criterion, return {"entities": [], "search_notes": "no entities matched all criteria"}."""


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _norm(s: str | None) -> str:
    import unicodedata
    if not s:
        return ""
    stripped = "".join(
        c for c in unicodedata.normalize("NFKD", str(s))
        if not unicodedata.combining(c)
    )
    return stripped.strip().lower()


_TYPE_ALIASES = {
    "university":     {"university", "universit", "hei", "higher education", "college"},
    "research center": {"research center", "research centre", "institute", "institut",
                        "research foundation", "rto", "research and technology"},
    "sme/startup":    {"sme", "startup", "start-up", "spin-off", "spinoff", "small enterprise"},
    "large company":  {"large company", "corporation", "group", "industries",
                       "ag", "plc", "sa", "spa", "gmbh"},
    "public body":    {"public body", "ministry", "agency", "authority",
                       "commission", "council", "government"},
    "ngo":            {"ngo", "non-profit", "nonprofit", "foundation", "association"},
}


def _matches_type(result_type: str, requested_type: str) -> bool:
    rt = _norm(result_type)
    req = _norm(requested_type)
    if not req:
        return True
    if not rt:
        return False
    if rt == req:
        return True
    aliases = _TYPE_ALIASES.get(req, {req})
    return any(alias in rt for alias in aliases)


def _matches_country(result_country: str, requested_country: str) -> bool:
    rc = _norm(result_country)
    req = _norm(requested_country)
    if not req:
        return True
    if not rc:
        return False
    if rc == req:
        return True
    # country aliases (Spain/España, UK/United Kingdom, etc.)
    aliases = {
        "spain":   {"spain", "espana", "es"},
        "germany": {"germany", "deutschland", "de"},
        "italy":   {"italy", "italia", "it"},
        "france":  {"france", "fr"},
        "portugal": {"portugal", "pt"},
        "united kingdom": {"united kingdom", "uk", "great britain", "england", "scotland", "wales"},
        "ireland": {"ireland", "ie"},
        "netherlands": {"netherlands", "holland", "nl"},
        "czechia": {"czechia", "czech republic"},
        "turkey":  {"turkey", "turkiye"},
    }
    for canonical, group in aliases.items():
        if req in group and rc in group:
            return True
    return rc.startswith(req) or req.startswith(rc)


def _matches_sector(result_blob: str, requested_sector: str) -> bool:
    if not requested_sector:
        return True
    blob = _norm(result_blob)
    req = _norm(requested_sector)
    if not blob:
        return False
    # split sector into keywords (handles "agri-food" / "agri food" / "agrifood")
    tokens = [t for t in req.replace("/", " ").replace("-", " ").split() if len(t) > 2]
    if not tokens:
        return req in blob
    # need at least one significant token to appear in the description
    return any(tok in blob for tok in tokens)


def _validate_results(
    entities: list[dict],
    *,
    entity_type: str | None,
    country: str | None,
    sector: str | None,
) -> tuple[list[dict], list[dict]]:
    """Return (passing, dropped). Each passing entity gets a `match_badges` list."""
    passing: list[dict] = []
    dropped: list[dict] = []
    for e in entities:
        badges: list[str] = []
        ok = True
        if entity_type:
            if _matches_type(e.get("type", ""), entity_type):
                badges.append(f"✓ {entity_type}")
            else:
                ok = False
        if country:
            if _matches_country(e.get("country", ""), country):
                badges.append(f"✓ {country}")
            else:
                ok = False
        if sector:
            sector_blob = " ".join([
                str(e.get("sector") or ""),
                str(e.get("why_relevant") or ""),
                str(e.get("name") or ""),
            ])
            if _matches_sector(sector_blob, sector):
                badges.append(f"✓ {sector}")
            else:
                ok = False
        if ok:
            e["match_badges"] = badges
            passing.append(e)
        else:
            dropped.append(e)
    return passing, dropped


def discover_entities_unified(
    *,
    entity_name: str | None = None,
    entity_type: str | None = None,
    country: str | None = None,
    sector: str | None = None,
    desired_count: int = 15,
) -> dict:
    """
    Unified discovery — accepts any combination of (entity_name, entity_type,
    country, sector). At least one must be supplied. Asks Claude to return
    candidates matching ALL provided criteria, then post-validates each one
    against the filters and drops any that fail.

    Returns:
      {
        "entities": [...passing entities, each with a 'match_badges' list...],
        "search_notes": str,
        "total_returned": int,    # what Claude gave us
        "total_passed": int,      # what survived validation
        "filtered_out": int,
      }
    """
    if not any([entity_name, entity_type, country, sector]):
        raise ValueError("supply at least one of entity_name, entity_type, country, sector")
    criteria_lines: list[str] = []
    if entity_name:
        criteria_lines.append(f"Entity name (or close match): {entity_name}")
    if entity_type:
        criteria_lines.append(f"Entity type (must match exactly): {entity_type}")
    if country:
        criteria_lines.append(f"Country (must be headquartered here): {country}")
    if sector:
        criteria_lines.append(f"Sector / research area (must be primary focus): {sector}")
    user_message = (
        f"Find up to {desired_count} entities matching ALL the criteria below. "
        "Return ZERO entities rather than partial matches.\n\n"
        + "\n".join(criteria_lines)
        + "\n\nReturn JSON only."
    )
    result = llm_client.generate_json(
        UNIFIED_DISCOVERY_SYSTEM_PROMPT, user_message, temperature=0.3,
    )
    if not isinstance(result, dict):
        return {
            "entities": [],
            "search_notes": f"unexpected response: {type(result).__name__}",
            "total_returned": 0, "total_passed": 0, "filtered_out": 0,
        }

    raw_entities = result.get("entities") or []
    notes = result.get("search_notes", "") or ""
    for e in raw_entities:
        e.setdefault("name", "")
        e.setdefault("short_name", "")
        e.setdefault("country", country or "")
        e.setdefault("type", entity_type or "")
        e.setdefault("sector", sector or "")
        e.setdefault("why_relevant", "")
        e.setdefault("known_eu_projects", [])
        e.setdefault("confidence", "medium")

    passing, dropped = _validate_results(
        raw_entities,
        entity_type=entity_type,
        country=country,
        sector=sector,
    )

    return {
        "entities": passing,
        "search_notes": notes,
        "total_returned": len(raw_entities),
        "total_passed": len(passing),
        "filtered_out": len(dropped),
    }


if __name__ == "__main__":
    import json
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "IRTA"
    country = sys.argv[2] if len(sys.argv) > 2 else "Spain"
    print(json.dumps(research_entity(name, country), indent=2, ensure_ascii=False))
