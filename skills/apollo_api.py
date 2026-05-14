"""
Apollo.io API wrapper.

Public API
----------
search_people(company_name, country=None, titles=None) -> list[dict]
search_company(company_name, country=None) -> dict | None
enrich_contact(email) -> dict | None

Endpoints used (POST):
  https://api.apollo.io/api/v1/mixed_people/search
  https://api.apollo.io/api/v1/mixed_companies/search
  https://api.apollo.io/api/v1/people/match

Auth: X-Api-Key header. (Note: the task spec asked for api_key in the
request body, but Apollo's current API rejects that with 422 INVALID_API_KEY_LOCATION
and explicitly requires the header. We honor the working contract.)

Returned dicts are normalized:
  {name, email, title, linkedin_url, phone, company_name, ...}

Errors:
  Raises ApolloError on 4xx/5xx after a single 429 retry. Network errors are
  caught and re-raised as ApolloError so callers can handle them uniformly.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

PEOPLE_SEARCH_URL = "https://api.apollo.io/api/v1/mixed_people/search"
COMPANIES_SEARCH_URL = "https://api.apollo.io/api/v1/mixed_companies/search"
PEOPLE_MATCH_URL = "https://api.apollo.io/api/v1/people/match"

DEFAULT_TITLES = [
    "Project Manager",
    "Research Director",
    "Grants Manager",
    "Research Support",
    "Principal Investigator",
    "Project Coordinator",
    "Head of Research",
    "Administration Manager",
]

REQUEST_TIMEOUT = 30
RATE_LIMIT_PAUSE = 0.4  # gentle pause after each successful call

_API_KEY = (os.getenv("APOLLO_API_KEY") or "").strip()


class ApolloError(RuntimeError):
    """Raised for Apollo API failures (auth, network, HTTP errors)."""


def is_configured() -> bool:
    """True iff APOLLO_API_KEY is present in .env."""
    return bool(_API_KEY)


def _post(url: str, payload: dict) -> dict:
    if not _API_KEY:
        raise ApolloError("APOLLO_API_KEY missing in .env")
    headers = {
        "Cache-Control": "no-cache",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Api-Key": _API_KEY,
    }
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            time.sleep(2)
            resp = requests.post(url, json=body, headers=headers, timeout=REQUEST_TIMEOUT)
        if resp.status_code >= 400:
            raise ApolloError(f"Apollo {resp.status_code}: {resp.text[:300]}")
    except requests.RequestException as e:
        raise ApolloError(f"network error calling Apollo: {e}") from e

    time.sleep(RATE_LIMIT_PAUSE)
    return resp.json()


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def _phone(person: dict) -> str | None:
    nums = person.get("phone_numbers") or []
    if isinstance(nums, list) and nums:
        first = nums[0] or {}
        return first.get("sanitized_number") or first.get("raw_number")
    return None


def _normalize_person(p: dict) -> dict:
    org = p.get("organization") or {}
    name = p.get("name") or " ".join(filter(None, [p.get("first_name"), p.get("last_name")])).strip()
    return {
        "name": name or None,
        "email": p.get("email"),
        "title": p.get("title"),
        "linkedin_url": p.get("linkedin_url"),
        "phone": _phone(p),
        "company_name": org.get("name") or p.get("organization_name"),
        "country": p.get("country"),
        "city": p.get("city"),
        "apollo_id": p.get("id"),
        "apollo_organization_id": org.get("id") or p.get("organization_id"),
    }


def _normalize_org(o: dict) -> dict:
    return {
        "name": o.get("name"),
        "domain": o.get("primary_domain") or o.get("website_url"),
        "industry": o.get("industry"),
        "country": (o.get("country") or "").strip() or None,
        "city": o.get("city"),
        "size": o.get("estimated_num_employees"),
        "linkedin_url": o.get("linkedin_url"),
        "apollo_id": o.get("id"),
    }


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def search_people(
    company_name: str,
    country: str | None = None,
    titles: list[str] | None = None,
) -> list[dict]:
    """Find people at the given company filtered by EU project-management titles."""
    if not company_name:
        return []
    payload: dict[str, Any] = {
        "page": 1,
        "per_page": 25,
        "person_titles": titles if titles is not None else DEFAULT_TITLES,
        "organization_names": [company_name],
    }
    if country:
        payload["person_locations"] = [country]
    data = _post(PEOPLE_SEARCH_URL, payload)
    people = data.get("people") or []
    return [_normalize_person(p) for p in people]


def search_company(company_name: str, country: str | None = None) -> dict | None:
    """Look up a single best-match organization."""
    if not company_name:
        return None
    payload: dict[str, Any] = {
        "page": 1,
        "per_page": 5,
        "q_organization_name": company_name,
    }
    if country:
        payload["organization_locations"] = [country]
    data = _post(COMPANIES_SEARCH_URL, payload)
    orgs = data.get("organizations") or data.get("accounts") or []
    return _normalize_org(orgs[0]) if orgs else None


def enrich_contact(email: str) -> dict | None:
    """Resolve a known email to a full Apollo person profile."""
    if not email:
        return None
    payload = {"email": email, "reveal_personal_emails": False}
    data = _post(PEOPLE_MATCH_URL, payload)
    person = data.get("person")
    return _normalize_person(person) if person else None
