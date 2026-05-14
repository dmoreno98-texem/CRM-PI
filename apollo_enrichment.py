"""
Standalone module — Apollo.io enrichment.

Reads enrichment_queue.json (produced by alfred_pipeline.py) and, for each
entity that lacks contact info, queries Apollo to find candidate people whose
job titles match what we need.

Apollo endpoints used:
  POST https://api.apollo.io/api/v1/mixed_companies/search
  POST https://api.apollo.io/api/v1/mixed_people/search

Outputs enriched_contacts.json. Each entry is shaped so it can be re-classified
as a Tier 3 (Known Entity, New Contact) record and re-fed into the pipeline.

If APOLLO_API_KEY is missing, the script prints a clear message and exits 0.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).parent
QUEUE_JSON = ROOT / "enrichment_queue.json"
OUTPUT_JSON = ROOT / "enriched_contacts.json"

ORG_URL = "https://api.apollo.io/api/v1/mixed_companies/search"
PEOPLE_URL = "https://api.apollo.io/api/v1/mixed_people/search"

TARGET_TITLES = [
    "Project Manager",
    "Research Director",
    "Research Support",
    "Grants Manager",
    "Principal Investigator",
    "Project Coordinator",
    "Head of Research",
]

PER_PAGE_PEOPLE = 10
PER_PAGE_ORG = 5
RATE_LIMIT_SECONDS = 0.4

load_dotenv(ROOT / ".env")
APOLLO_KEY = (os.getenv("APOLLO_API_KEY") or "").strip()


def _headers() -> dict:
    return {
        "Cache-Control": "no-cache",
        "Content-Type": "application/json",
        "X-Api-Key": APOLLO_KEY,
    }


def _post(url: str, payload: dict) -> dict:
    resp = requests.post(url, json=payload, headers=_headers(), timeout=30)
    if resp.status_code == 429:
        time.sleep(2)
        resp = requests.post(url, json=payload, headers=_headers(), timeout=30)
    resp.raise_for_status()
    return resp.json()


def find_organization(name: str, country: str | None) -> dict | None:
    payload: dict = {
        "q_organization_name": name,
        "page": 1,
        "per_page": PER_PAGE_ORG,
    }
    if country:
        payload["organization_locations"] = [country]
    data = _post(ORG_URL, payload)
    orgs = data.get("organizations") or data.get("accounts") or []
    return orgs[0] if orgs else None


def find_people(org_id: str | None, name_fallback: str) -> list[dict]:
    payload: dict = {
        "page": 1,
        "per_page": PER_PAGE_PEOPLE,
        "person_titles": TARGET_TITLES,
    }
    if org_id:
        payload["organization_ids"] = [org_id]
    else:
        payload["organization_names"] = [name_fallback]
    data = _post(PEOPLE_URL, payload)
    return data.get("people") or []


def _phone(person: dict) -> str | None:
    nums = person.get("phone_numbers") or []
    if nums and isinstance(nums, list):
        first = nums[0] or {}
        return first.get("sanitized_number") or first.get("raw_number")
    return None


def enrich_one(entry: dict) -> list[dict]:
    name = entry.get("entity_name") or entry.get("short_name")
    country = entry.get("country")
    if not name:
        return []
    print(f"  Apollo lookup: {name} ({country or '-'})")
    try:
        org = find_organization(name, country)
        org_id = org.get("id") if org else None
        people = find_people(org_id, name)
    except requests.HTTPError as e:
        print(f"    ! Apollo error for {name}: {e}")
        return []
    except requests.RequestException as e:
        print(f"    ! Network error for {name}: {e}")
        return []

    out: list[dict] = []
    for p in people:
        out.append({
            "tier": 3,
            "tier_label": "Known Entity, New Contact",
            "source_entity_id": entry.get("id"),
            "entity_name": name,
            "short_name": entry.get("short_name"),
            "country": country,
            "pic_number": entry.get("pic_number"),
            "project": entry.get("project"),
            "contact_name": p.get("name"),
            "contact_email": p.get("email"),
            "contact_role": p.get("title"),
            "linkedin_url": p.get("linkedin_url"),
            "phone": _phone(p),
            "apollo_person_id": p.get("id"),
            "apollo_organization_id": p.get("organization_id"),
        })
    print(f"    Found {len(out)} candidate contacts")
    return out


def run() -> list[dict]:
    if not APOLLO_KEY:
        print("APOLLO_API_KEY not set in .env — skipping Apollo enrichment.")
        print("Add APOLLO_API_KEY=... to .env, then re-run: python apollo_enrichment.py")
        return []
    if not QUEUE_JSON.exists():
        print(f"{QUEUE_JSON.name} not found — run alfred_pipeline.py first to create it.")
        return []

    queue = json.loads(QUEUE_JSON.read_text(encoding="utf-8"))
    print(f"Apollo enrichment for {len(queue)} entities")
    enriched: list[dict] = []
    for entry in queue:
        enriched.extend(enrich_one(entry))
        time.sleep(RATE_LIMIT_SECONDS)

    OUTPUT_JSON.write_text(json.dumps(enriched, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUTPUT_JSON.name} — {len(enriched)} candidate contacts")
    return enriched


if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        print(f"FATAL: {e}", file=sys.stderr)
        sys.exit(1)
