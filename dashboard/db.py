"""
SQLite persistence for SUN INT SDR's CRM.

Two-level data model (P3):
  entities      — one row per organisation we know (deduplicated)
  contacts      — one row per person we know, FK → entities
  leads         — one row per active sales opportunity, FK → contacts + entities
  interactions  — append-only action log, FK → leads (lead_id == legacy contact_id)

Legacy table (preserved for backward compat + migration source):
  pipeline      — one row per (entity, contact, project) tuple

The legacy `pipeline` table is kept around for source-of-truth migration and is
no longer the primary read path. New code reads/writes entities + contacts +
leads. Old helpers (get_contact, upsert_contact, get_all_contacts) still work
on the legacy table so existing call sites (actions.py, run_pipeline.py) keep
running while the CRM views are migrated to the new model.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "contacts.db"

PIPELINE_STAGES = [
    "IDENTIFIED",
    "OUTREACH_SENT",
    "RESPONDED",
    "QUALIFYING",
    "MEETING_SCHEDULED",
    "PROPOSAL_SENT",
    "CLOSED_WON",
    "CLOSED_LOST",
    "NURTURE",
]

ACTIVE_STAGES = PIPELINE_STAGES[:6]
TERMINAL_STAGES = PIPELINE_STAGES[6:]

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

SCHEMA_LEGACY = """
CREATE TABLE IF NOT EXISTS pipeline (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id      TEXT UNIQUE,
    entity_name     TEXT,
    contact_name    TEXT,
    contact_email   TEXT,
    country         TEXT,
    tier            INTEGER,
    tier_label      TEXT,
    stage           TEXT DEFAULT 'IDENTIFIED',
    priority_score  REAL,
    trojan_horse    TEXT,
    email_subject   TEXT,
    email_body      TEXT,
    email_language  TEXT,
    source          TEXT,
    project_name    TEXT,
    deal_value_eur  REAL,
    extra_json      TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS interactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id  TEXT,
    action_type TEXT,
    channel     TEXT,
    content     TEXT,
    notes       TEXT,
    timestamp   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_pipeline_stage ON pipeline(stage);
CREATE INDEX IF NOT EXISTS idx_pipeline_tier  ON pipeline(tier);
CREATE INDEX IF NOT EXISTS idx_interactions_contact ON interactions(contact_id);
"""

SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS entities (
    entity_id    TEXT PRIMARY KEY,
    entity_name  TEXT NOT NULL,
    short_name   TEXT,
    country      TEXT,
    entity_type  TEXT,
    pic_number   TEXT,
    website      TEXT,
    sector       TEXT,
    description  TEXT,
    projects     TEXT,
    notes        TEXT,
    vat_number   TEXT,
    address      TEXT,
    city         TEXT,
    postcode     TEXT,
    extra_json   TEXT,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id             TEXT PRIMARY KEY,
    lead_id              TEXT,
    contact_id           TEXT,
    entity_id            TEXT,
    offer_number         TEXT,
    date                 TEXT,
    service_type         TEXT,
    client_name          TEXT,
    vat_number           TEXT,
    address              TEXT,
    city                 TEXT,
    country              TEXT,
    postcode             TEXT,
    phone                TEXT,
    email                TEXT,
    project_reference    TEXT,
    services_description TEXT,
    status               TEXT DEFAULT 'DRAFT',
    created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (lead_id) REFERENCES leads(lead_id)
);

CREATE INDEX IF NOT EXISTS idx_offers_lead ON offers(lead_id);
CREATE INDEX IF NOT EXISTS idx_offers_entity ON offers(entity_id);

CREATE TABLE IF NOT EXISTS contacts (
    contact_id     TEXT PRIMARY KEY,
    entity_id      TEXT NOT NULL,
    contact_name   TEXT NOT NULL,
    contact_email  TEXT,
    contact_role   TEXT,
    contact_phone  TEXT,
    research_group TEXT,
    linkedin_url   TEXT,
    project_name   TEXT,
    source         TEXT,
    notes          TEXT,
    extra_json     TEXT,
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (entity_id) REFERENCES entities(entity_id)
);

CREATE TABLE IF NOT EXISTS leads (
    lead_id        TEXT PRIMARY KEY,
    contact_id     TEXT NOT NULL,
    entity_id      TEXT NOT NULL,
    stage          TEXT DEFAULT 'IDENTIFIED',
    priority_score REAL,
    tier           INTEGER,
    tier_label     TEXT,
    trojan_horse   TEXT,
    pain_point     TEXT,
    email_subject  TEXT,
    email_body     TEXT,
    email_language TEXT,
    deal_value_eur REAL,
    extra_json     TEXT,
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (contact_id) REFERENCES contacts(contact_id),
    FOREIGN KEY (entity_id) REFERENCES entities(entity_id)
);

CREATE INDEX IF NOT EXISTS idx_contacts_entity  ON contacts(entity_id);
CREATE INDEX IF NOT EXISTS idx_leads_contact    ON leads(contact_id);
CREATE INDEX IF NOT EXISTS idx_leads_entity     ON leads(entity_id);
CREATE INDEX IF NOT EXISTS idx_leads_stage      ON leads(stage);
"""


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in rows)


def init_db() -> None:
    """Idempotent init: creates legacy + v2 schemas, then runs migration if needed."""
    with get_conn() as conn:
        conn.executescript(SCHEMA_LEGACY)
        conn.executescript(SCHEMA_V2)
        # Add lead_id column to legacy interactions table (for clarity)
        if not _column_exists(conn, "interactions", "lead_id"):
            conn.execute("ALTER TABLE interactions ADD COLUMN lead_id TEXT")
            conn.execute(
                "UPDATE interactions SET lead_id = contact_id WHERE lead_id IS NULL"
            )
        # Backfill columns added after the v2 schema shipped.
        if not _column_exists(conn, "entities", "projects"):
            conn.execute("ALTER TABLE entities ADD COLUMN projects TEXT")
        if not _column_exists(conn, "contacts", "research_group"):
            conn.execute("ALTER TABLE contacts ADD COLUMN research_group TEXT")
        for col in ("vat_number", "address", "city", "postcode"):
            if not _column_exists(conn, "entities", col):
                conn.execute(f"ALTER TABLE entities ADD COLUMN {col} TEXT DEFAULT ''")
        # Drop legacy FK from interactions(contact_id) → pipeline(contact_id).
        # Old DBs created the table with that FK, which now blocks inserting
        # interactions for v2 leads that have no pipeline row.
        fks = conn.execute("PRAGMA foreign_key_list(interactions)").fetchall()
        if any(r["table"] == "pipeline" for r in fks):
            conn.executescript("""
                CREATE TABLE interactions_new (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    contact_id  TEXT,
                    action_type TEXT,
                    channel     TEXT,
                    content     TEXT,
                    notes       TEXT,
                    timestamp   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    lead_id     TEXT
                );
                INSERT INTO interactions_new
                  (id, contact_id, action_type, channel, content, notes, timestamp, lead_id)
                  SELECT id, contact_id, action_type, channel, content, notes, timestamp, lead_id
                    FROM interactions;
                DROP TABLE interactions;
                ALTER TABLE interactions_new RENAME TO interactions;
                CREATE INDEX IF NOT EXISTS idx_interactions_contact ON interactions(contact_id);
                CREATE INDEX IF NOT EXISTS idx_interactions_lead    ON interactions(lead_id);
            """)
        # Run the entity/contact/lead migration if v2 tables are empty.
        n_entities = conn.execute("SELECT COUNT(*) AS n FROM entities").fetchone()["n"]
        n_pipeline = conn.execute("SELECT COUNT(*) AS n FROM pipeline").fetchone()["n"]
    if n_entities == 0 and n_pipeline > 0:
        migrate_pipeline_to_v2()


# ---------------------------------------------------------------------------
# String helpers (deterministic IDs, dedup)
# ---------------------------------------------------------------------------


def _norm(s: str | None) -> str:
    if not s:
        return ""
    stripped = "".join(
        c for c in unicodedata.normalize("NFKD", str(s))
        if not unicodedata.combining(c)
    )
    return re.sub(r"\s+", " ", stripped.strip().lower())


def _slug(s: str, max_len: int = 32) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", _norm(s)).strip("_")
    return base[:max_len] if base else "x"


def _short_hash(s: str, length: int = 6) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:length]


def _entity_id_for(entity_name: str, country: str | None = None, pic: str | None = None) -> str:
    """Stable id: PIC if given else slug(name) + short hash for collision safety."""
    if pic:
        return f"PIC{re.sub(r'[^0-9A-Za-z]', '', str(pic))[:12]}"
    base = f"{_norm(entity_name)}|{_norm(country or '')}"
    return f"E_{_slug(entity_name, 24)}_{_short_hash(base)}"


def _contact_id_for(entity_id: str, name: str, email: str | None = None) -> str:
    base = f"{entity_id}|{_norm(name)}|{_norm(email or '')}"
    return f"C_{_slug(name, 16)}_{_short_hash(base)}"


def _lead_id_for(contact_id: str, project: str | None = None) -> str:
    base = f"{contact_id}|{_norm(project or '')}|{uuid.uuid4().hex[:6]}"
    return f"L_{_slug(contact_id.replace('C_', '', 1), 16)}_{_short_hash(base)}"


# ---------------------------------------------------------------------------
# Entity helpers
# ---------------------------------------------------------------------------


_ENTITY_FIELDS = [
    "entity_id", "entity_name", "short_name", "country", "entity_type",
    "pic_number", "website", "sector", "description", "projects",
    "notes", "vat_number", "address", "city", "postcode", "extra_json",
]


def _row_to_entity(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if d.get("extra_json"):
        try:
            d["extra"] = json.loads(d["extra_json"])
        except (TypeError, json.JSONDecodeError):
            d["extra"] = {}
    else:
        d["extra"] = {}
    return d


def upsert_entity(
    *,
    entity_name: str,
    country: str | None = None,
    short_name: str | None = None,
    entity_type: str | None = None,
    pic_number: str | None = None,
    website: str | None = None,
    sector: str | None = None,
    description: str | None = None,
    projects: str | None = None,
    notes: str | None = None,
    vat_number: str | None = None,
    address: str | None = None,
    city: str | None = None,
    postcode: str | None = None,
    extra: dict | None = None,
) -> str:
    """
    Insert or update an entity. Dedupe priority (Change 3 spec):
      1. by pic_number (if supplied)
      2. by short_name (acronym) — case-insensitive, country-scoped
      3. by exact case-insensitive name match (any country)
      4. by accent-stripped lowercase name match (cross-script)
    Returns entity_id.
    """
    if not entity_name:
        raise ValueError("entity_name is required")

    eid: str | None = None
    name_norm = _norm(entity_name)
    with get_conn() as conn:
        if pic_number:
            row = conn.execute(
                "SELECT entity_id FROM entities WHERE pic_number = ?",
                (str(pic_number),),
            ).fetchone()
            if row:
                eid = row["entity_id"]
        if not eid and short_name:
            row = conn.execute(
                "SELECT entity_id FROM entities "
                "WHERE LOWER(short_name) = LOWER(?) "
                "AND short_name IS NOT NULL AND short_name != '' "
                "AND COALESCE(LOWER(country),'') = COALESCE(LOWER(?),'')",
                (short_name, country or ""),
            ).fetchone()
            if row:
                eid = row["entity_id"]
            if not eid:
                # acronym match across any country (rare but covers data drift)
                row = conn.execute(
                    "SELECT entity_id FROM entities "
                    "WHERE LOWER(short_name) = LOWER(?) "
                    "AND short_name IS NOT NULL AND short_name != ''",
                    (short_name,),
                ).fetchone()
                if row:
                    eid = row["entity_id"]
        if not eid:
            row = conn.execute(
                "SELECT entity_id FROM entities WHERE LOWER(entity_name) = LOWER(?)",
                (entity_name,),
            ).fetchone()
            if row:
                eid = row["entity_id"]
        if not eid:
            # accent-stripped fuzzy match — handles "Agroalimentàries" vs "Agroalimentaries"
            for r in conn.execute("SELECT entity_id, entity_name FROM entities").fetchall():
                if _norm(r["entity_name"]) == name_norm and name_norm:
                    eid = r["entity_id"]
                    break

        if not eid:
            eid = _entity_id_for(entity_name, country=country, pic=pic_number)

        payload = {
            "entity_id": eid,
            "entity_name": entity_name,
            "short_name": short_name or "",
            "country": country or "",
            "entity_type": entity_type or "",
            "pic_number": str(pic_number) if pic_number else "",
            "website": website or "",
            "sector": sector or "",
            "description": description or "",
            "projects": projects or "",
            "notes": notes or "",
            "vat_number": vat_number or "",
            "address": address or "",
            "city": city or "",
            "postcode": postcode or "",
            "extra_json": json.dumps(extra or {}, ensure_ascii=False, default=str),
        }
        existing = conn.execute(
            "SELECT * FROM entities WHERE entity_id = ?", (eid,)
        ).fetchone()
        if existing:
            cols = [c for c in _ENTITY_FIELDS if c != "entity_id"]
            # Only overwrite fields that have a non-empty new value (don't blank existing data).
            # Special case: projects merges existing + new (deduped, comma-joined).
            if projects:
                payload["projects"] = _merge_project_list(
                    existing["projects"] if "projects" in existing.keys() else "",
                    projects,
                )
            sets = ", ".join(
                f"{c} = CASE WHEN COALESCE(:{c},'') = '' THEN {c} ELSE :{c} END"
                for c in cols
            )
            conn.execute(
                f"UPDATE entities SET {sets}, updated_at = CURRENT_TIMESTAMP "
                f"WHERE entity_id = :entity_id",
                payload,
            )
        else:
            placeholders = ", ".join(f":{c}" for c in _ENTITY_FIELDS)
            conn.execute(
                f"INSERT INTO entities ({', '.join(_ENTITY_FIELDS)}) VALUES ({placeholders})",
                payload,
            )
    return eid


def _merge_project_list(existing: str | None, new: str | None) -> str:
    """Merge two comma-separated project lists, preserving order, deduping case-insensitively."""
    out: list[str] = []
    seen: set[str] = set()
    for blob in (existing or "", new or ""):
        for token in (t.strip() for t in str(blob).split(",")):
            if not token:
                continue
            key = token.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(token)
    return ", ".join(out)


def update_entity_fields(entity_id: str, **fields) -> None:
    """Update arbitrary entity columns. Empty strings ARE persisted (so the user
    can clear a field via the edit form). Pass keyword args matching column names."""
    allowed = {c for c in _ENTITY_FIELDS if c != "entity_id"} | {"updated_at"}
    payload = {k: v for k, v in fields.items() if k in allowed}
    if not payload:
        return
    sets = ", ".join(f"{k} = :{k}" for k in payload)
    payload["entity_id"] = entity_id
    with get_conn() as conn:
        conn.execute(
            f"UPDATE entities SET {sets}, updated_at = CURRENT_TIMESTAMP "
            f"WHERE entity_id = :entity_id",
            payload,
        )


def find_entity_by_dedup_keys(
    *,
    pic_number: str | None = None,
    short_name: str | None = None,
    entity_name: str | None = None,
) -> dict | None:
    """Search the entities table using the same dedup priority as upsert_entity.
    Returns the matched entity dict or None. Used by search to merge Scout
    candidates with existing CRM rows."""
    name_norm = _norm(entity_name) if entity_name else ""
    with get_conn() as conn:
        if pic_number:
            row = conn.execute(
                "SELECT * FROM entities WHERE pic_number = ?", (str(pic_number),)
            ).fetchone()
            if row:
                return _row_to_entity(row)
        if short_name:
            row = conn.execute(
                "SELECT * FROM entities "
                "WHERE LOWER(short_name) = LOWER(?) "
                "AND short_name IS NOT NULL AND short_name != ''",
                (short_name,),
            ).fetchone()
            if row:
                return _row_to_entity(row)
        if entity_name:
            row = conn.execute(
                "SELECT * FROM entities WHERE LOWER(entity_name) = LOWER(?)",
                (entity_name,),
            ).fetchone()
            if row:
                return _row_to_entity(row)
            for r in conn.execute("SELECT * FROM entities").fetchall():
                if _norm(r["entity_name"]) == name_norm and name_norm:
                    return _row_to_entity(r)
    return None


def get_entity(entity_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM entities WHERE entity_id = ?", (entity_id,)
        ).fetchone()
    return _row_to_entity(row)


def get_all_entities() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM entities ORDER BY entity_name ASC"
        ).fetchall()
    return [_row_to_entity(r) for r in rows]


def entity_stats() -> dict[str, int]:
    """Aggregate counts useful for the CRM dashboard."""
    with get_conn() as conn:
        total_entities = conn.execute("SELECT COUNT(*) AS n FROM entities").fetchone()["n"]
        total_contacts = conn.execute("SELECT COUNT(*) AS n FROM contacts").fetchone()["n"]
        total_leads = conn.execute("SELECT COUNT(*) AS n FROM leads").fetchone()["n"]
        entities_with_leads = conn.execute(
            "SELECT COUNT(DISTINCT entity_id) AS n FROM leads"
        ).fetchone()["n"]
    return {
        "entities": total_entities,
        "contacts": total_contacts,
        "leads": total_leads,
        "entities_with_leads": entities_with_leads,
    }


# ---------------------------------------------------------------------------
# Contact (people) helpers
# ---------------------------------------------------------------------------


_CONTACT_FIELDS = [
    "contact_id", "entity_id", "contact_name", "contact_email",
    "contact_role", "contact_phone", "research_group", "linkedin_url",
    "project_name", "source", "notes", "extra_json",
]


def _row_to_person(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if d.get("extra_json"):
        try:
            d["extra"] = json.loads(d["extra_json"])
        except (TypeError, json.JSONDecodeError):
            d["extra"] = {}
    else:
        d["extra"] = {}
    return d


def upsert_contact_person(
    *,
    entity_id: str,
    contact_name: str,
    contact_email: str | None = None,
    contact_role: str | None = None,
    contact_phone: str | None = None,
    research_group: str | None = None,
    linkedin_url: str | None = None,
    project_name: str | None = None,
    source: str | None = None,
    notes: str | None = None,
    extra: dict | None = None,
) -> str:
    """
    Insert or update a person. Dedupe within entity (Change 3 spec):
      1. by lowercased email if present
      2. else by lowercased name match — merges across project_name so the same
         person discovered through two different projects is one contact, with
         their project list growing.
    Returns contact_id.
    """
    if not entity_id or not contact_name:
        raise ValueError("entity_id and contact_name are required")

    cid: str | None = None
    with get_conn() as conn:
        if contact_email:
            row = conn.execute(
                "SELECT contact_id FROM contacts "
                "WHERE entity_id = ? AND LOWER(contact_email) = LOWER(?)",
                (entity_id, contact_email),
            ).fetchone()
            if row:
                cid = row["contact_id"]
        if not cid:
            row = conn.execute(
                "SELECT contact_id FROM contacts "
                "WHERE entity_id = ? AND LOWER(contact_name) = LOWER(?)",
                (entity_id, contact_name),
            ).fetchone()
            if row:
                cid = row["contact_id"]
        if not cid:
            cid = _contact_id_for(entity_id, contact_name, contact_email)

        payload = {
            "contact_id": cid,
            "entity_id": entity_id,
            "contact_name": contact_name,
            "contact_email": contact_email or "",
            "contact_role": contact_role or "",
            "contact_phone": contact_phone or "",
            "research_group": research_group or "",
            "linkedin_url": linkedin_url or "",
            "project_name": project_name or "",
            "source": source or "",
            "notes": notes or "",
            "extra_json": json.dumps(extra or {}, ensure_ascii=False, default=str),
        }
        existing = conn.execute(
            "SELECT * FROM contacts WHERE contact_id = ?", (cid,)
        ).fetchone()
        if existing:
            cols = [c for c in _CONTACT_FIELDS if c != "contact_id"]
            # Merge project_name: the same person can show up under multiple
            # projects — keep all of them so the entity card shows the full list.
            if project_name:
                payload["project_name"] = _merge_project_list(
                    existing["project_name"] if "project_name" in existing.keys() else "",
                    project_name,
                )
            sets = ", ".join(
                f"{c} = CASE WHEN COALESCE(:{c},'') = '' THEN {c} ELSE :{c} END"
                for c in cols
            )
            conn.execute(
                f"UPDATE contacts SET {sets}, updated_at = CURRENT_TIMESTAMP "
                f"WHERE contact_id = :contact_id",
                payload,
            )
        else:
            placeholders = ", ".join(f":{c}" for c in _CONTACT_FIELDS)
            conn.execute(
                f"INSERT INTO contacts ({', '.join(_CONTACT_FIELDS)}) VALUES ({placeholders})",
                payload,
            )
    return cid


def update_contact_fields(contact_id: str, **fields) -> None:
    """Update arbitrary contact columns. Empty strings ARE persisted (so the
    user can clear a field via the edit form)."""
    allowed = {c for c in _CONTACT_FIELDS if c not in ("contact_id", "entity_id")}
    payload = {k: v for k, v in fields.items() if k in allowed}
    if not payload:
        return
    sets = ", ".join(f"{k} = :{k}" for k in payload)
    payload["contact_id"] = contact_id
    with get_conn() as conn:
        conn.execute(
            f"UPDATE contacts SET {sets}, updated_at = CURRENT_TIMESTAMP "
            f"WHERE contact_id = :contact_id",
            payload,
        )


def delete_contact(contact_id: str) -> None:
    """Hard-delete a contact and everything that depends on it.

    Cascade order: interactions tied to the contact's lead(s) → leads → contact.
    Also clears any legacy interactions that referenced the contact directly.
    """
    with get_conn() as conn:
        # Collect lead ids first so we can also remove interactions that
        # reference them via lead_id (covers historical rows where the
        # interaction's contact_id field was the lead_id).
        lead_ids = [
            r["lead_id"] for r in conn.execute(
                "SELECT lead_id FROM leads WHERE contact_id = ?", (contact_id,)
            ).fetchall()
        ]
        if lead_ids:
            placeholders = ",".join("?" * len(lead_ids))
            conn.execute(
                f"DELETE FROM interactions WHERE lead_id IN ({placeholders})",
                lead_ids,
            )
            conn.execute(
                f"DELETE FROM interactions WHERE contact_id IN ({placeholders})",
                lead_ids,
            )
        conn.execute(
            "DELETE FROM interactions WHERE contact_id = ? OR lead_id = ?",
            (contact_id, contact_id),
        )
        conn.execute("DELETE FROM leads WHERE contact_id = ?", (contact_id,))
        conn.execute("DELETE FROM contacts WHERE contact_id = ?", (contact_id,))


def delete_entity(entity_id: str) -> None:
    """Hard-delete an entity and everything that depends on it.

    Cascade order: interactions → leads → contacts → entity. Each contact
    is removed via delete_contact() so any lingering legacy interactions get
    swept up too.
    """
    with get_conn() as conn:
        contact_ids = [
            r["contact_id"] for r in conn.execute(
                "SELECT contact_id FROM contacts WHERE entity_id = ?", (entity_id,)
            ).fetchall()
        ]
    for cid in contact_ids:
        delete_contact(cid)
    with get_conn() as conn:
        # Belt-and-braces: any leads that somehow point at the entity but
        # whose contact was already gone, plus the entity row itself.
        lead_ids = [
            r["lead_id"] for r in conn.execute(
                "SELECT lead_id FROM leads WHERE entity_id = ?", (entity_id,)
            ).fetchall()
        ]
        if lead_ids:
            placeholders = ",".join("?" * len(lead_ids))
            conn.execute(
                f"DELETE FROM interactions WHERE lead_id IN ({placeholders})",
                lead_ids,
            )
        conn.execute("DELETE FROM leads WHERE entity_id = ?", (entity_id,))
        conn.execute("DELETE FROM entities WHERE entity_id = ?", (entity_id,))


def get_contact_person(contact_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM contacts WHERE contact_id = ?", (contact_id,)
        ).fetchone()
    return _row_to_person(row)


def get_contacts_for_entity(entity_id: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM contacts WHERE entity_id = ? ORDER BY contact_name ASC",
            (entity_id,),
        ).fetchall()
    return [_row_to_person(r) for r in rows]


# ---------------------------------------------------------------------------
# Lead helpers
# ---------------------------------------------------------------------------


_LEAD_FIELDS = [
    "lead_id", "contact_id", "entity_id", "stage", "priority_score",
    "tier", "tier_label", "trojan_horse", "pain_point",
    "email_subject", "email_body", "email_language",
    "deal_value_eur", "extra_json",
]


def _row_to_lead(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if d.get("extra_json"):
        try:
            d["extra"] = json.loads(d["extra_json"])
        except (TypeError, json.JSONDecodeError):
            d["extra"] = {}
    else:
        d["extra"] = {}
    return d


def create_lead(
    *,
    contact_id: str,
    entity_id: str,
    lead_id: str | None = None,
    stage: str = "IDENTIFIED",
    priority_score: float | None = None,
    tier: int | None = None,
    tier_label: str | None = None,
    trojan_horse: str | None = None,
    pain_point: str | None = None,
    email_subject: str | None = None,
    email_body: str | None = None,
    email_language: str | None = None,
    deal_value_eur: float | None = None,
    extra: dict | None = None,
) -> str:
    """
    Create or update a lead. If a lead already exists for this contact (any
    stage), it's UPDATED rather than duplicated. Returns lead_id.
    """
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT lead_id FROM leads WHERE contact_id = ? ORDER BY created_at LIMIT 1",
            (contact_id,),
        ).fetchone()
        if existing:
            lead_id = existing["lead_id"]
        elif not lead_id:
            lead_id = _lead_id_for(contact_id)

        payload = {
            "lead_id": lead_id,
            "contact_id": contact_id,
            "entity_id": entity_id,
            "stage": stage,
            "priority_score": priority_score,
            "tier": tier,
            "tier_label": tier_label or "",
            "trojan_horse": trojan_horse or "",
            "pain_point": pain_point or "",
            "email_subject": email_subject or "",
            "email_body": email_body or "",
            "email_language": email_language or "",
            "deal_value_eur": deal_value_eur,
            "extra_json": json.dumps(extra or {}, ensure_ascii=False, default=str),
        }
        if existing:
            cols = [c for c in _LEAD_FIELDS if c not in ("lead_id", "contact_id", "entity_id")]
            sets = ", ".join(f"{c} = :{c}" for c in cols)
            conn.execute(
                f"UPDATE leads SET {sets}, updated_at = CURRENT_TIMESTAMP "
                f"WHERE lead_id = :lead_id",
                payload,
            )
        else:
            placeholders = ", ".join(f":{c}" for c in _LEAD_FIELDS)
            conn.execute(
                f"INSERT INTO leads ({', '.join(_LEAD_FIELDS)}) VALUES ({placeholders})",
                payload,
            )
    return lead_id


def get_lead(lead_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM leads WHERE lead_id = ?", (lead_id,)
        ).fetchone()
    return _row_to_lead(row)


def get_lead_for_contact(contact_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM leads WHERE contact_id = ? ORDER BY created_at LIMIT 1",
            (contact_id,),
        ).fetchone()
    return _row_to_lead(row)


def get_all_leads(stages: Iterable[str] | None = None) -> list[dict]:
    query = "SELECT * FROM leads"
    params: list[Any] = []
    if stages:
        stages = list(stages)
        query += " WHERE stage IN (" + ",".join("?" * len(stages)) + ")"
        params.extend(stages)
    query += " ORDER BY priority_score DESC, lead_id ASC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_lead(r) for r in rows]


def get_leads_with_join(stages: Iterable[str] | None = None) -> list[dict]:
    """Leads joined with contact + entity info — what the CRM list views need."""
    query = (
        "SELECT l.*, c.contact_name, c.contact_email, c.contact_role, c.project_name, "
        "       e.entity_name, e.short_name, e.country, e.entity_type "
        "FROM leads l "
        "JOIN contacts c ON l.contact_id = c.contact_id "
        "JOIN entities e ON l.entity_id = e.entity_id"
    )
    params: list[Any] = []
    if stages:
        stages = list(stages)
        query += " WHERE l.stage IN (" + ",".join("?" * len(stages)) + ")"
        params.extend(stages)
    query += " ORDER BY l.priority_score DESC, e.entity_name ASC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def update_lead_stage(lead_id: str, stage: str, *, deal_value_eur: float | None = None) -> None:
    if stage not in PIPELINE_STAGES:
        raise ValueError(f"unknown stage: {stage}")
    with get_conn() as conn:
        if deal_value_eur is not None:
            conn.execute(
                "UPDATE leads SET stage = ?, deal_value_eur = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE lead_id = ?",
                (stage, deal_value_eur, lead_id),
            )
        else:
            conn.execute(
                "UPDATE leads SET stage = ?, updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
                (stage, lead_id),
            )


def update_lead_email(lead_id: str, *, subject: str, body: str, language: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE leads SET email_subject = ?, email_body = ?, "
            "email_language = COALESCE(?, email_language), "
            "updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
            (subject, body, language, lead_id),
        )


def update_lead_trojan_horse(lead_id: str, trojan_horse: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE leads SET trojan_horse = ?, updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
            (trojan_horse, lead_id),
        )


def lead_stage_counts() -> dict[str, int]:
    out = {s: 0 for s in PIPELINE_STAGES}
    with get_conn() as conn:
        for row in conn.execute(
            "SELECT stage, COUNT(*) AS n FROM leads GROUP BY stage"
        ).fetchall():
            out[row["stage"]] = row["n"]
    return out


def lead_tier_counts() -> dict[int, int]:
    out: dict[int, int] = {}
    with get_conn() as conn:
        for row in conn.execute(
            "SELECT tier, COUNT(*) AS n FROM leads WHERE tier IS NOT NULL GROUP BY tier"
        ).fetchall():
            out[int(row["tier"])] = row["n"]
    return out


def lead_country_counts(limit: int = 10) -> list[tuple[str, int]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT e.country, COUNT(*) AS n FROM leads l "
            "JOIN entities e ON l.entity_id = e.entity_id "
            "WHERE e.country IS NOT NULL AND e.country != '' "
            "GROUP BY e.country ORDER BY n DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [(r["country"], r["n"]) for r in rows]


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------


def migrate_pipeline_to_v2() -> dict:
    """
    Walk every legacy `pipeline` row, dedupe entities and contacts, and create
    a corresponding lead. Preserves interactions by linking lead_id to the old
    pipeline.contact_id (which is what interactions.contact_id holds).
    """
    summary = {"entities": 0, "contacts": 0, "leads": 0, "skipped": 0}
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM pipeline").fetchall()

    for r in rows:
        d = dict(r)
        extra = {}
        if d.get("extra_json"):
            try:
                extra = json.loads(d["extra_json"]) or {}
            except (TypeError, json.JSONDecodeError):
                extra = {}

        entity_name = d.get("entity_name") or extra.get("entity_name")
        if not entity_name:
            summary["skipped"] += 1
            continue

        entity_id = upsert_entity(
            entity_name=entity_name,
            country=d.get("country") or extra.get("country"),
            short_name=extra.get("short_name"),
            entity_type=extra.get("entity_type"),
            pic_number=extra.get("pic_number"),
            website=extra.get("website"),
            sector=extra.get("niche") or extra.get("sector"),
            description=extra.get("description"),
            extra={k: v for k, v in extra.items() if k in (
                "ideal_client_signals", "trigger_events",
            )},
        )
        summary["entities"] += 1

        contact_name = d.get("contact_name") or extra.get("contact_name") or "(unknown)"
        contact_id_v2 = upsert_contact_person(
            entity_id=entity_id,
            contact_name=contact_name,
            contact_email=d.get("contact_email") or extra.get("contact_email"),
            contact_role=extra.get("contact_role"),
            project_name=d.get("project_name") or extra.get("project"),
            source=d.get("source") or extra.get("source"),
            extra={k: v for k, v in extra.items() if k in (
                "their_role", "our_role", "relationship_quality", "is_proposal_only",
                "linkedin_url", "phone",
            )},
        )
        summary["contacts"] += 1

        legacy_lead_id = d.get("contact_id")
        # Only create a lead if there's substantive sales data — otherwise the
        # pipeline row is just a parked contact.
        has_sales_data = any([
            d.get("email_subject"), d.get("email_body"), d.get("trojan_horse"),
            d.get("tier"), d.get("stage") not in (None, "IDENTIFIED"),
        ])
        if has_sales_data:
            create_lead(
                contact_id=contact_id_v2,
                entity_id=entity_id,
                lead_id=legacy_lead_id,
                stage=d.get("stage") or "IDENTIFIED",
                priority_score=d.get("priority_score"),
                tier=d.get("tier"),
                tier_label=d.get("tier_label"),
                trojan_horse=d.get("trojan_horse"),
                pain_point=extra.get("pain_point"),
                email_subject=d.get("email_subject"),
                email_body=d.get("email_body"),
                email_language=d.get("email_language") or extra.get("language"),
                deal_value_eur=d.get("deal_value_eur"),
                extra={k: v for k, v in extra.items() if k in (
                    "company", "niche", "concrete_benefit", "social_proof",
                    "contact_excuse", "cta_schedule", "outreach_approach",
                )},
            )
            summary["leads"] += 1

    return summary


# ---------------------------------------------------------------------------
# Legacy pipeline helpers (kept for backward compat)
# ---------------------------------------------------------------------------


_PIPELINE_FIELDS = [
    "contact_id", "entity_name", "contact_name", "contact_email", "country",
    "tier", "tier_label", "stage", "priority_score",
    "trojan_horse", "email_subject", "email_body", "email_language",
    "source", "project_name", "deal_value_eur", "extra_json",
]


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if d.get("extra_json"):
        try:
            d["extra"] = json.loads(d["extra_json"])
        except (TypeError, json.JSONDecodeError):
            d["extra"] = {}
    else:
        d["extra"] = {}
    return d


def _from_processed(processed: dict, *, source: str | None = None, stage: str = "IDENTIFIED") -> dict:
    extra = {k: v for k, v in processed.items() if k not in (
        "extra_json", "created_at", "updated_at", "id",
    )}
    return {
        "contact_id":     processed.get("id") or processed.get("contact_id") or "",
        "entity_name":    processed.get("entity_name") or "",
        "contact_name":   processed.get("contact_name") or "",
        "contact_email":  processed.get("contact_email") or "",
        "country":        processed.get("country") or "",
        "tier":           processed.get("tier"),
        "tier_label":     processed.get("tier_label") or "",
        "stage":          stage,
        "priority_score": processed.get("priority_score"),
        "trojan_horse":   processed.get("trojan_horse") or "",
        "email_subject":  processed.get("email_subject") or "",
        "email_body":     processed.get("email_body") or "",
        "email_language": processed.get("email_language") or processed.get("language") or "",
        "source":         source or processed.get("source") or "",
        "project_name":   processed.get("project") or "",
        "deal_value_eur": None,
        "extra_json":     json.dumps(extra, ensure_ascii=False, default=str),
    }


def upsert_contact(processed: dict, *, source: str | None = None, stage: str = "IDENTIFIED") -> str:
    """
    Legacy wrapper. Writes to the legacy `pipeline` table AND mirrors into the
    new entities/contacts/leads tables so old call sites keep working while the
    UI migrates to the v2 model.
    """
    row = _from_processed(processed, source=source, stage=stage)
    if not row["contact_id"]:
        ent = (row["entity_name"] or "X").upper().replace(" ", "_")[:24]
        proj = (row["project_name"] or "X").upper().replace(" ", "_")[:18]
        row["contact_id"] = f"{proj}_{ent}_{(row['contact_name'] or '').upper().replace(' ', '_')[:12]}"

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT stage FROM pipeline WHERE contact_id = ?",
            (row["contact_id"],),
        ).fetchone()
        if existing:
            row["stage"] = existing["stage"]
            cols = [c for c in _PIPELINE_FIELDS if c != "contact_id"]
            sets = ", ".join(f"{c} = :{c}" for c in cols)
            conn.execute(
                f"UPDATE pipeline SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE contact_id = :contact_id",
                row,
            )
        else:
            placeholders = ", ".join(f":{c}" for c in _PIPELINE_FIELDS)
            conn.execute(
                f"INSERT INTO pipeline ({', '.join(_PIPELINE_FIELDS)}) VALUES ({placeholders})",
                row,
            )

    # Mirror into the v2 model
    try:
        extra = processed.copy()
        eid = upsert_entity(
            entity_name=row["entity_name"],
            country=row["country"],
            short_name=extra.get("short_name"),
            sector=extra.get("niche") or extra.get("sector"),
            pic_number=extra.get("pic_number"),
        )
        cid = upsert_contact_person(
            entity_id=eid,
            contact_name=row["contact_name"] or "(unknown)",
            contact_email=row["contact_email"],
            contact_role=extra.get("contact_role"),
            project_name=row["project_name"],
            source=row["source"],
            extra={k: v for k, v in extra.items() if k in (
                "their_role", "our_role", "relationship_quality", "is_proposal_only",
            )},
        )
        has_sales_data = any([
            row["email_subject"], row["email_body"], row["trojan_horse"],
            row["tier"], row["stage"] not in (None, "IDENTIFIED"),
        ])
        if has_sales_data:
            create_lead(
                contact_id=cid,
                entity_id=eid,
                lead_id=row["contact_id"],
                stage=row["stage"],
                priority_score=row["priority_score"],
                tier=row["tier"],
                tier_label=row["tier_label"],
                trojan_horse=row["trojan_horse"],
                pain_point=extra.get("pain_point"),
                email_subject=row["email_subject"],
                email_body=row["email_body"],
                email_language=row["email_language"],
                extra={k: v for k, v in extra.items() if k in (
                    "company", "niche", "concrete_benefit", "social_proof",
                    "contact_excuse", "cta_schedule", "outreach_approach",
                )},
            )
    except Exception as e:
        # Mirroring failure shouldn't break legacy callers.
        print(f"  [db] v2 mirror failed for {row['contact_id']}: {e}")

    return row["contact_id"]


def get_contact(contact_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM pipeline WHERE contact_id = ?", (contact_id,)
        ).fetchone()
    return _row_to_dict(row)


def get_all_contacts(stages: Iterable[str] | None = None) -> list[dict]:
    query = "SELECT * FROM pipeline"
    params: list[Any] = []
    if stages:
        stages = list(stages)
        query += " WHERE stage IN (" + ",".join("?" * len(stages)) + ")"
        params.extend(stages)
    query += " ORDER BY priority_score DESC, entity_name ASC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def update_stage(contact_id: str, stage: str, *, deal_value_eur: float | None = None) -> None:
    """Legacy: updates pipeline.stage AND leads.stage (lead_id == contact_id)."""
    if stage not in PIPELINE_STAGES:
        raise ValueError(f"unknown stage: {stage}")
    with get_conn() as conn:
        if deal_value_eur is not None:
            conn.execute(
                "UPDATE pipeline SET stage = ?, deal_value_eur = ?, updated_at = CURRENT_TIMESTAMP WHERE contact_id = ?",
                (stage, deal_value_eur, contact_id),
            )
            conn.execute(
                "UPDATE leads SET stage = ?, deal_value_eur = ?, updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
                (stage, deal_value_eur, contact_id),
            )
        else:
            conn.execute(
                "UPDATE pipeline SET stage = ?, updated_at = CURRENT_TIMESTAMP WHERE contact_id = ?",
                (stage, contact_id),
            )
            conn.execute(
                "UPDATE leads SET stage = ?, updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
                (stage, contact_id),
            )


def update_email(contact_id: str, *, subject: str, body: str, language: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE pipeline SET email_subject = ?, email_body = ?, "
            "email_language = COALESCE(?, email_language), "
            "updated_at = CURRENT_TIMESTAMP WHERE contact_id = ?",
            (subject, body, language, contact_id),
        )
        conn.execute(
            "UPDATE leads SET email_subject = ?, email_body = ?, "
            "email_language = COALESCE(?, email_language), "
            "updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
            (subject, body, language, contact_id),
        )


def update_trojan_horse(contact_id: str, trojan_horse: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE pipeline SET trojan_horse = ?, updated_at = CURRENT_TIMESTAMP WHERE contact_id = ?",
            (trojan_horse, contact_id),
        )
        conn.execute(
            "UPDATE leads SET trojan_horse = ?, updated_at = CURRENT_TIMESTAMP WHERE lead_id = ?",
            (trojan_horse, contact_id),
        )


def merge_extra(contact_id: str, additional: dict) -> None:
    contact = get_contact(contact_id)
    if not contact:
        return
    extra = contact.get("extra") or {}
    extra.update(additional)
    with get_conn() as conn:
        conn.execute(
            "UPDATE pipeline SET extra_json = ?, updated_at = CURRENT_TIMESTAMP WHERE contact_id = ?",
            (json.dumps(extra, ensure_ascii=False, default=str), contact_id),
        )


# ---------------------------------------------------------------------------
# Interactions
# ---------------------------------------------------------------------------


def add_interaction(
    contact_id: str | None = None,
    *,
    action_type: str,
    channel: str,
    content: str = "",
    notes: str = "",
    lead_id: str | None = None,
) -> None:
    """Insert an interaction. Accepts either contact_id (legacy) or lead_id (v2)."""
    cid = contact_id or lead_id or ""
    lid = lead_id or contact_id or ""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO interactions (contact_id, lead_id, action_type, channel, content, notes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (cid, lid, action_type, channel, content, notes),
        )


def get_interactions(contact_id: str) -> list[dict]:
    """Returns interactions where either contact_id OR lead_id matches."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM interactions WHERE contact_id = ? OR lead_id = ? "
            "ORDER BY timestamp DESC",
            (contact_id, contact_id),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Aggregates / analytics (legacy — operates on pipeline table)
# ---------------------------------------------------------------------------


def stage_counts() -> dict[str, int]:
    out = {s: 0 for s in PIPELINE_STAGES}
    with get_conn() as conn:
        for row in conn.execute("SELECT stage, COUNT(*) AS n FROM pipeline GROUP BY stage").fetchall():
            out[row["stage"]] = row["n"]
    return out


def tier_counts() -> dict[int, int]:
    out: dict[int, int] = {}
    with get_conn() as conn:
        for row in conn.execute("SELECT tier, COUNT(*) AS n FROM pipeline WHERE tier IS NOT NULL GROUP BY tier").fetchall():
            out[int(row["tier"])] = row["n"]
    return out


def country_counts(limit: int = 10) -> list[tuple[str, int]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT country, COUNT(*) AS n FROM pipeline WHERE country IS NOT NULL AND country != '' "
            "GROUP BY country ORDER BY n DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [(r["country"], r["n"]) for r in rows]


def days_in_stage(record: dict) -> int:
    ts = record.get("updated_at")
    if not ts:
        return 0
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", ""))
    except ValueError:
        return 0
    delta = datetime.now() - dt
    return max(0, delta.days)


# ---------------------------------------------------------------------------
# Bootstrap from v2 artifacts (legacy)
# ---------------------------------------------------------------------------


def bootstrap_from_artifacts(*, force: bool = False) -> int:
    init_db()
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM pipeline").fetchone()["n"]
    if n > 0 and not force:
        return 0

    classified_path = ROOT / "classified_contacts.json"
    inputs_path = ROOT / "outreach_inputs.json"
    emails_path = ROOT / "final_emails.json"
    if not classified_path.exists():
        return 0

    classified = json.loads(classified_path.read_text(encoding="utf-8"))
    inputs = (
        {x.get("id"): x for x in json.loads(inputs_path.read_text(encoding="utf-8"))}
        if inputs_path.exists() else {}
    )
    emails = (
        {x.get("id"): x for x in json.loads(emails_path.read_text(encoding="utf-8"))}
        if emails_path.exists() else {}
    )

    inserted = 0
    for c in classified:
        cid = c.get("id")
        if not cid:
            continue
        ip = inputs.get(cid, {})
        em = emails.get(cid, {})
        merged = dict(c)
        for k in ("company", "niche", "pain_point", "trojan_horse",
                  "concrete_benefit", "social_proof",
                  "contact_excuse", "cta_schedule"):
            if ip.get(k):
                merged[k] = ip[k]
        if em.get("subject"):
            merged["email_subject"] = em["subject"]
        if em.get("body"):
            merged["email_body"] = em["body"]
        if em.get("language"):
            merged["email_language"] = em["language"]
        upsert_contact(merged, source=c.get("source") or "partner_excel")
        inserted += 1
    return inserted


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------


_OFFER_FIELDS = [
    "offer_id", "lead_id", "contact_id", "entity_id",
    "offer_number", "date", "service_type", "client_name",
    "vat_number", "address", "city", "country", "postcode",
    "phone", "email", "project_reference", "services_description",
    "status",
]

PROGRAMME_TOKENS = {
    "horizon": "HE", "he ": "HE", "h2020": "H2020", "primra": "PRIMA",
    "prima": "PRIMA", "interreg": "INTRG", "eic": "EIC", "life": "LIFE",
}


def _offer_programme_token(project_reference: str | None) -> str:
    if not project_reference:
        return "GEN"
    pr = project_reference.lower()
    for token, code in PROGRAMME_TOKENS.items():
        if token in pr:
            return code
    head = project_reference.strip().split("-")[0].split()[0] if project_reference.strip() else ""
    head = re.sub(r"[^A-Za-z0-9]", "", head).upper()
    return head[:6] or "GEN"


def next_offer_number(programme: str | None = None, *, year: int | None = None) -> str:
    """Generate ID-{PROGRAMME}-{NNNN}-{YEAR}, monotonically per programme/year."""
    yr = year or datetime.now().year
    prog = (programme or "GEN").upper().replace(" ", "")
    pattern = f"ID-{prog}-%-{yr}"
    with get_conn() as conn:
        row = conn.execute(
            "SELECT offer_number FROM offers WHERE offer_number LIKE ? "
            "ORDER BY offer_number DESC LIMIT 1",
            (pattern,),
        ).fetchone()
    nn = 1
    if row and row["offer_number"]:
        m = re.search(r"-(\d{4})-\d{4}$", row["offer_number"])
        if m:
            nn = int(m.group(1)) + 1
    return f"ID-{prog}-{nn:04d}-{yr}"


def create_offer(
    *,
    lead_id: str | None = None,
    contact_id: str | None = None,
    entity_id: str | None = None,
    offer_number: str | None = None,
    date: str | None = None,
    service_type: str = "",
    client_name: str = "",
    vat_number: str = "",
    address: str = "",
    city: str = "",
    country: str = "",
    postcode: str = "",
    phone: str = "",
    email: str = "",
    project_reference: str = "",
    services_description: str = "",
    status: str = "DRAFT",
) -> str:
    """Insert a new offer. Returns offer_id."""
    if not offer_number:
        offer_number = next_offer_number(_offer_programme_token(project_reference))
    offer_id = f"O_{_short_hash(offer_number + uuid.uuid4().hex, 10)}"
    payload = {
        "offer_id": offer_id,
        "lead_id": lead_id or "",
        "contact_id": contact_id or "",
        "entity_id": entity_id or "",
        "offer_number": offer_number,
        "date": date or datetime.now().strftime("%Y-%m-%d"),
        "service_type": service_type,
        "client_name": client_name,
        "vat_number": vat_number,
        "address": address,
        "city": city,
        "country": country,
        "postcode": postcode,
        "phone": phone,
        "email": email,
        "project_reference": project_reference,
        "services_description": services_description,
        "status": status,
    }
    placeholders = ", ".join(f":{c}" for c in _OFFER_FIELDS)
    with get_conn() as conn:
        conn.execute(
            f"INSERT INTO offers ({', '.join(_OFFER_FIELDS)}) VALUES ({placeholders})",
            payload,
        )
    return offer_id


def update_offer(offer_id: str, **fields) -> None:
    allowed = {c for c in _OFFER_FIELDS if c != "offer_id"}
    payload = {k: v for k, v in fields.items() if k in allowed}
    if not payload:
        return
    sets = ", ".join(f"{k} = :{k}" for k in payload)
    payload["offer_id"] = offer_id
    with get_conn() as conn:
        conn.execute(
            f"UPDATE offers SET {sets}, updated_at = CURRENT_TIMESTAMP "
            f"WHERE offer_id = :offer_id",
            payload,
        )


def get_offer(offer_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM offers WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    return dict(row) if row else None


def get_offers_for_lead(lead_id: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM offers WHERE lead_id = ? ORDER BY created_at DESC",
            (lead_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_offer(offer_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM offers WHERE offer_id = ?", (offer_id,))


# ---------------------------------------------------------------------------
# Lead-level helpers used by v2 actions
# ---------------------------------------------------------------------------


def get_contact_for_lead(lead_id: str) -> dict | None:
    """Resolve a lead_id back to its contact row (v2). Falls back to legacy
    pipeline lookup so callers that pass a legacy contact_id still work."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT c.* FROM contacts c JOIN leads l ON l.contact_id = c.contact_id "
            "WHERE l.lead_id = ?",
            (lead_id,),
        ).fetchone()
    if row:
        return _row_to_person(row)
    # Legacy fallback: lead_id may actually be a pipeline.contact_id.
    return get_contact(lead_id)


def get_entity_for_lead(lead_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT e.* FROM entities e JOIN leads l ON l.entity_id = e.entity_id "
            "WHERE l.lead_id = ?",
            (lead_id,),
        ).fetchone()
    return _row_to_entity(row)
