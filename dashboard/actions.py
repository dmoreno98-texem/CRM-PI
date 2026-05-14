"""
CRM action handlers (v2).

Each function takes a lead_id and operates on the v2 leads/contacts/entities
tables. Functions that regenerate content (follow-up, new offer, call script)
call the LLM.

Kept thin and dependency-free of streamlit so they're easy to test/reuse.
"""

from __future__ import annotations

import json
from typing import Any

from agents import messenger
from skills import llm_client
from skills.email_framework import (
    DEFAULT_SENDER_FIRST_NAME,
    LANGUAGE_BY_COUNTRY,
    validate_body,
)

from . import db


COMPANY_NAME = "artica+i"


# ---------------------------------------------------------------------------
# Stage moves (no LLM)
# ---------------------------------------------------------------------------


def mark_outreach_sent(lead_id: str, channel: str = "email") -> None:
    lead = db.get_lead(lead_id)
    if not lead:
        return
    db.update_lead_stage(lead_id, "OUTREACH_SENT")
    db.add_interaction(
        lead_id=lead_id,
        action_type="email_sent",
        channel=channel,
        content=lead.get("email_subject") or "Outreach sent",
    )


def log_call(lead_id: str, *, outcome: str, notes: str = "", action_type: str = "call_logged") -> None:
    """outcome: 'answered' | 'no_answer' | 'voicemail'.
    action_type defaults to 'call_logged' but may be 'manual_call' / 'ai_call'."""
    db.add_interaction(
        lead_id=lead_id,
        action_type=action_type,
        channel="phone",
        content=outcome,
        notes=notes,
    )
    if outcome == "answered":
        db.update_lead_stage(lead_id, "QUALIFYING")
    else:
        lead = db.get_lead(lead_id)
        if lead and lead.get("stage") == "IDENTIFIED":
            db.update_lead_stage(lead_id, "OUTREACH_SENT")


def mark_proposal_sent(lead_id: str, notes: str = "") -> None:
    db.update_lead_stage(lead_id, "PROPOSAL_SENT")
    db.add_interaction(
        lead_id=lead_id, action_type="proposal_sent", channel="email",
        content="Proposal delivered", notes=notes,
    )


def schedule_meeting(lead_id: str, *, when: str, notes: str = "") -> None:
    db.update_lead_stage(lead_id, "MEETING_SCHEDULED")
    db.add_interaction(
        lead_id=lead_id, action_type="meeting_scheduled", channel="calendar",
        content=f"Meeting scheduled for {when}", notes=notes,
    )


def move_to_nurture(lead_id: str, *, reengage_on: str | None = None, notes: str = "") -> None:
    db.update_lead_stage(lead_id, "NURTURE")
    content = f"Moved to nurture; re-engage on {reengage_on}" if reengage_on else "Moved to nurture"
    db.add_interaction(
        lead_id=lead_id, action_type="nurture", channel="internal",
        content=content, notes=notes,
    )


def close_won(lead_id: str, *, deal_value_eur: float | None = None, notes: str = "") -> None:
    db.update_lead_stage(lead_id, "CLOSED_WON", deal_value_eur=deal_value_eur)
    content = f"Deal closed — €{deal_value_eur:,.0f}" if deal_value_eur else "Deal closed"
    db.add_interaction(
        lead_id=lead_id, action_type="closed_won", channel="internal",
        content=content, notes=notes,
    )


def close_lost(lead_id: str, *, reason: str = "", notes: str = "") -> None:
    db.update_lead_stage(lead_id, "CLOSED_LOST")
    db.add_interaction(
        lead_id=lead_id, action_type="closed_lost", channel="internal",
        content=reason or "Lost", notes=notes,
    )


def add_note(lead_id: str, text: str) -> None:
    db.add_interaction(
        lead_id=lead_id, action_type="note", channel="internal",
        content=(text or "").strip()[:120], notes=text,
    )


def mark_responded(lead_id: str, notes: str = "") -> None:
    db.update_lead_stage(lead_id, "RESPONDED")
    db.add_interaction(
        lead_id=lead_id, action_type="response_received", channel="email",
        content="Prospect responded", notes=notes,
    )


# ---------------------------------------------------------------------------
# Content regeneration (LLM)
# ---------------------------------------------------------------------------


def _rich_for_lead(lead_id: str) -> dict | None:
    """Reconstruct the rich dict the agents expect from lead + contact + entity."""
    lead = db.get_lead(lead_id)
    if not lead:
        return None
    contact = db.get_contact_for_lead(lead_id) or {}
    entity = db.get_entity_for_lead(lead_id) or {}

    contact_extra = contact.get("extra") or {}
    lead_extra = lead.get("extra") or {}
    entity_extra = entity.get("extra") or {}

    rich: dict[str, Any] = {**entity_extra, **contact_extra, **lead_extra}
    rich.update({
        "id": lead_id,
        "lead_id": lead_id,
        "contact_id": lead.get("contact_id"),
        "entity_id": lead.get("entity_id"),
        "entity_name": entity.get("entity_name"),
        "short_name": entity.get("short_name"),
        "country": entity.get("country"),
        "contact_name": contact.get("contact_name"),
        "contact_email": contact.get("contact_email"),
        "contact_role": contact.get("contact_role"),
        "contact_phone": contact.get("contact_phone"),
        "project": contact.get("project_name"),
        "project_name": contact.get("project_name"),
        "tier": lead.get("tier"),
        "tier_label": lead.get("tier_label"),
        "trojan_horse": lead.get("trojan_horse"),
        "pain_point": lead.get("pain_point"),
        "email_subject": lead.get("email_subject"),
        "email_body": lead.get("email_body"),
        "email_language": lead.get("email_language"),
        "language": lead.get("email_language"),
    })
    return rich


def regenerate_followup(lead_id: str) -> dict:
    """Draft a NEW email with a different angle from the original."""
    rich = _rich_for_lead(lead_id)
    if not rich:
        return {}
    previous_subject = rich.get("email_subject", "") or ""
    previous_body = (rich.get("email_body", "") or "")[:600]

    system = (
        "You draft FOLLOW-UP emails for an EU R&D project management consultancy. "
        "The first email got no reply. Write a short follow-up (~120-160 words) in "
        "the contact's language with a DIFFERENT angle than the original — pick one "
        "of: time-sensitive deadline angle, alternative pain point, social proof "
        "with a fresh case study. Do NOT repeat the original subject or body. "
        "Open with a one-line acknowledgement of having written before. Keep the "
        "Trojan Horse offer alive but reframed. End with a softer CTA ('worth 15 "
        "minutes?'). Sign-off: 'Diego / EU R&D Project Manager / 10+ years... / "
        f"{COMPANY_NAME}' (translate). "
        "Return JSON: {\"subject\": ..., \"body\": ..., \"language\": ...}."
    )
    user = json.dumps({
        "contact_first_name": (rich.get("contact_name") or "").split()[0],
        "entity_name": rich.get("entity_name"),
        "country": rich.get("country"),
        "language": rich.get("email_language") or rich.get("language") or "EN",
        "project": rich.get("project_name") or rich.get("project"),
        "tier": rich.get("tier"),
        "trojan_horse": rich.get("trojan_horse"),
        "pain_point": rich.get("pain_point"),
        "previous_email_subject": previous_subject,
        "previous_email_body_excerpt": previous_body,
        "company_name": COMPANY_NAME,
    }, ensure_ascii=False, indent=2)
    result = llm_client.generate_json(system, user, temperature=0.65)
    subject = result.get("subject", "") if isinstance(result, dict) else ""
    body = result.get("body", "") if isinstance(result, dict) else ""
    language = result.get("language") if isinstance(result, dict) else None

    if subject and body:
        db.update_lead_email(lead_id, subject=subject, body=body, language=language)
        db.add_interaction(
            lead_id=lead_id,
            action_type="followup_drafted",
            channel="email",
            content=subject,
            notes=f"Follow-up email regenerated by {COMPANY_NAME} SDR",
        )
    return {"subject": subject, "body": body, "language": language}


def generate_followup(lead_id: str) -> dict:
    """Spec-compatible name for regenerate_followup — same behaviour."""
    return regenerate_followup(lead_id)


def regenerate_email(lead_id: str) -> dict:
    """Re-run the Messenger agent for the current lead."""
    rich = _rich_for_lead(lead_id)
    if not rich:
        return {}
    drafted = messenger.draft_email(rich)
    if drafted.get("email_subject"):
        db.update_lead_email(
            lead_id,
            subject=drafted["email_subject"],
            body=drafted.get("email_body", ""),
            language=drafted.get("email_language"),
        )
        db.add_interaction(
            lead_id=lead_id,
            action_type="email_regenerated",
            channel="email",
            content=drafted["email_subject"],
            notes="Email re-drafted by Messenger from current Trojan Horse",
        )
    return drafted


def save_email_edit(lead_id: str, *, subject: str, body: str) -> None:
    """Persist a user's manual edits to the email subject/body and log them."""
    if not db.get_lead(lead_id):
        return
    db.update_lead_email(lead_id, subject=subject, body=body)
    db.add_interaction(
        lead_id=lead_id,
        action_type="email_edited",
        channel="email",
        content=subject[:140],
        notes="Manual edit from CRM lead panel",
    )


def regenerate_offer(lead_id: str) -> dict:
    """Generate a fresh Trojan Horse with a different angle, then redraft the email."""
    rich = _rich_for_lead(lead_id)
    if not rich:
        return {}
    previous = rich.get("trojan_horse", "") or ""

    system = (
        "You generate alternative Trojan Horse value propositions for an EU R&D "
        "project management consultancy. Given a contact and the deliverable we "
        "already offered them, propose a DIFFERENT free deliverable with a fresh "
        "angle (compliance vs financial vs coordination vs reporting vs "
        "resubmission/proposal-improvement). Keep it specific to the contact. "
        "Return JSON: {\"trojan_horse\": ..., \"pain_point\": ..., "
        "\"concrete_benefit\": ..., \"social_proof\": ..., \"contact_excuse\": ...}."
    )
    user = json.dumps({
        "entity_name": rich.get("entity_name"),
        "country": rich.get("country"),
        "project": rich.get("project_name") or rich.get("project"),
        "tier": rich.get("tier"),
        "their_role": rich.get("their_role"),
        "is_proposal_only": rich.get("is_proposal_only"),
        "previous_trojan_horse": previous,
    }, ensure_ascii=False, indent=2)
    new_inputs = llm_client.generate_json(system, user, temperature=0.6)
    if not isinstance(new_inputs, dict) or not new_inputs.get("trojan_horse"):
        return {}

    db.update_lead_trojan_horse(lead_id, new_inputs["trojan_horse"])

    rich.update({k: v for k, v in new_inputs.items() if k in (
        "trojan_horse", "pain_point", "concrete_benefit",
        "social_proof", "contact_excuse",
    )})
    drafted = messenger.draft_email(rich)
    if drafted.get("email_subject"):
        db.update_lead_email(
            lead_id,
            subject=drafted["email_subject"],
            body=drafted.get("email_body", ""),
            language=drafted.get("email_language"),
        )
        db.add_interaction(
            lead_id=lead_id,
            action_type="offer_regenerated",
            channel="email",
            content=new_inputs["trojan_horse"][:160],
            notes=f"New angle generated by {COMPANY_NAME} SDR",
        )
    return drafted


# ---------------------------------------------------------------------------
# Call script generation (LLM) + manual / AI call logging
# ---------------------------------------------------------------------------


def _language_for_country(country: str | None) -> str:
    if not country:
        return "EN"
    import unicodedata as _u
    key = "".join(c for c in _u.normalize("NFKD", str(country))
                  if not _u.combining(c)).strip().upper()
    return LANGUAGE_BY_COUNTRY.get(key, "EN")


def generate_call_script(lead_id: str) -> dict:
    """
    Generate a 4-phase cold-call script + a voicemail script for this lead.
    Language: ES if entity country is Spain, else EN. Returns
    {"call_script": ..., "voicemail_script": ..., "language": "ES|EN"}.
    """
    rich = _rich_for_lead(lead_id)
    if not rich:
        return {}
    language = _language_for_country(rich.get("country"))

    if language == "ES":
        instructions = (
            "Genera dos scripts de llamada en frío en castellano para un SDR de "
            f"{COMPANY_NAME}, una consultora de gestión de proyectos europeos de I+D, "
            "siguiendo el framework de 4 fases:\n\n"
            "PHASE 1 — Apertura (5s): 'Hola [Name], soy Diego de "
            f"{COMPANY_NAME}. Sé que no esperaba mi llamada. Le robo 30 segundos "
            "para ver si tiene sentido hablar.'\n"
            "PHASE 2 — Contexto + Autoridad (10s): referenciar la entidad/proyecto "
            "específico del contacto. 'Trabajamos con entidades similares en [sector] "
            "ayudándoles con [servicio relevante].'\n"
            "PHASE 3 — Caballo de Troya (10s): 'Les hemos preparado un [deliverable "
            "específico] que creo le será muy útil. Es gratuito y sin compromiso.'\n"
            "PHASE 4 — CTA (5s): '¿Tendría 15 minutos esta semana para repasarlo "
            "juntos? Puedo adaptarme a su horario.'\n\n"
            "Genera también un mensaje de buzón de voz más corto (máx. 20 segundos)."
        )
    else:
        instructions = (
            "Generate two cold call scripts in English for an SDR at "
            f"{COMPANY_NAME}, an EU R&D project management consultancy, following "
            "the 4-phase framework:\n\n"
            "PHASE 1 — Opening (5s): 'Hi [Name], this is Diego from "
            f"{COMPANY_NAME}. I know you weren't expecting my call. 30 seconds to "
            "see if it makes sense to talk.'\n"
            "PHASE 2 — Context + Authority (10s): reference the contact's specific "
            "entity/project. 'We work with similar entities in [sector] helping "
            "them with [relevant service].'\n"
            "PHASE 3 — Trojan Horse (10s): 'We've prepared a [specific deliverable] "
            "I think you'll find very useful. Free, no strings attached.'\n"
            "PHASE 4 — CTA (5s): 'Would 15 minutes this week work to walk through "
            "it together? I can adapt to your schedule.'\n\n"
            "Also generate a shorter voicemail script (max 20 seconds)."
        )

    system = (
        instructions
        + "\n\nReturn STRICT JSON: {\"call_script\": <full call script as one string with "
        "\\n\\n between phases>, \"voicemail_script\": <voicemail string>, "
        "\"language\": \"ES\" or \"EN\"}. No commentary, no markdown fences."
    )
    user = json.dumps({
        "contact_first_name": (rich.get("contact_name") or "").split()[0],
        "contact_full_name": rich.get("contact_name"),
        "contact_role": rich.get("contact_role"),
        "entity_name": rich.get("entity_name"),
        "short_name": rich.get("short_name"),
        "country": rich.get("country"),
        "project": rich.get("project_name") or rich.get("project"),
        "sector": rich.get("sector") or rich.get("niche"),
        "tier": rich.get("tier"),
        "trojan_horse": rich.get("trojan_horse"),
        "pain_point": rich.get("pain_point"),
        "company_name": COMPANY_NAME,
        "caller_name": DEFAULT_SENDER_FIRST_NAME,
        "language": language,
    }, ensure_ascii=False, indent=2)
    result = llm_client.generate_json(system, user, temperature=0.55)
    if not isinstance(result, dict):
        return {"call_script": "", "voicemail_script": "", "language": language}
    result.setdefault("language", language)
    result.setdefault("call_script", "")
    result.setdefault("voicemail_script", "")
    return result


def log_manual_call(lead_id: str, *, outcome: str, notes: str = "") -> None:
    """A real human placed the call. Logs as manual_call and moves to OUTREACH_SENT."""
    log_call(lead_id, outcome=outcome, notes=notes, action_type="manual_call")


def log_ai_call(lead_id: str, *, notes: str = "") -> None:
    """AI dialer placeholder — logs the intent and moves to OUTREACH_SENT.
    Phase-2 feature, no real call placed yet."""
    db.add_interaction(
        lead_id=lead_id,
        action_type="ai_call",
        channel="phone",
        content="AI call queued (Phase-2 placeholder)",
        notes=notes or "AI calling integration coming in Phase 2",
    )
    lead = db.get_lead(lead_id)
    if lead and lead.get("stage") == "IDENTIFIED":
        db.update_lead_stage(lead_id, "OUTREACH_SENT")


# ---------------------------------------------------------------------------
# Offer creation
# ---------------------------------------------------------------------------


SERVICE_TYPE_PM_ES = "Gestión de Proyectos"
SERVICE_TYPE_PROPOSAL_ES = "Preparación y Presentación de Propuesta"

DEFAULT_PM_SERVICES = (
    "Gestión integral del proyecto desde la firma del Grant Agreement hasta "
    "los entregables finales y auditorías:\n"
    "- Coordinación administrativa y financiera con la Comisión y el consorcio\n"
    "- Preparación de informes técnicos y financieros periódicos\n"
    "- Justificación económica y soporte en auditorías\n"
    "- Gestión documental en Funding & Tenders Portal y SyGMa\n"
    "- Comunicación con socios y seguimiento de hitos\n"
    "Tarifa por horas o paquete cerrado según alcance."
)

DEFAULT_PROPOSAL_SERVICES = (
    "Preparación y presentación de la propuesta:\n"
    "- Análisis de la convocatoria y encaje del concepto\n"
    "- Coordinación del consorcio y asignación de tareas\n"
    "- Redacción y revisión de las partes A y B\n"
    "- Justificación de presupuesto y eligibility de costes\n"
    "- Subida en Funding & Tenders Portal hasta la submission\n"
    "Tarifa por proyecto."
)


def default_services_text(service_type: str) -> str:
    if SERVICE_TYPE_PM_ES.lower() in (service_type or "").lower() or "project management" in (service_type or "").lower():
        return DEFAULT_PM_SERVICES
    return DEFAULT_PROPOSAL_SERVICES


def create_offer_for_lead(
    lead_id: str,
    *,
    service_type: str,
    offer_number: str,
    date: str,
    client_name: str,
    vat_number: str = "",
    address: str = "",
    city: str = "",
    country: str = "",
    postcode: str = "",
    phone: str = "",
    email: str = "",
    project_reference: str = "",
    services_description: str = "",
) -> str | None:
    """Create an offer record linked to this lead, log an interaction and move
    the lead to PROPOSAL_SENT. Returns the offer_id."""
    lead = db.get_lead(lead_id)
    if not lead:
        return None
    offer_id = db.create_offer(
        lead_id=lead_id,
        contact_id=lead.get("contact_id"),
        entity_id=lead.get("entity_id"),
        offer_number=offer_number,
        date=date,
        service_type=service_type,
        client_name=client_name,
        vat_number=vat_number,
        address=address,
        city=city,
        country=country,
        postcode=postcode,
        phone=phone,
        email=email,
        project_reference=project_reference,
        services_description=services_description or default_services_text(service_type),
    )
    db.update_lead_stage(lead_id, "PROPOSAL_SENT")
    db.add_interaction(
        lead_id=lead_id,
        action_type="offer_created",
        channel="internal",
        content=f"{service_type} — {project_reference or '(no ref)'}",
        notes=f"Offer {offer_number} saved",
    )
    return offer_id
