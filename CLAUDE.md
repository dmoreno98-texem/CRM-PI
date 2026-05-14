# CLAUDE.md — Project Alfred (SUN INT SDR)

## Project Overview

**SUN INT SDR** (formerly "Alfred SDR") is an AI-powered Sales Development
Representative for **artica+i**, an EU R&D project management consultancy.
It operates as a multi-agent system where specialized sub-agents handle
different stages of the commercial pipeline: prospecting, contact enrichment,
classification, value proposition generation, and personalized outreach
drafting.

## The Service We Sell

**What:** Comprehensive EU R&D project management — from Grant Agreement signing through final deliverables, reports, and audits. Offered as full project management or flexible hourly packages for specific reporting periods, audits, or situations.

**For whom:** Research entities (universities, research centers, SMEs) participating in EU-funded projects (Horizon Europe, H2020, PRIMA, Interreg, EIC) who are overwhelmed by administrative burden.

**Price:** €10,000+ per engagement.

**Experience:** 10+ years. Expert in Funding & Tenders Portal, SyGMa, ECAS, and all EC platforms and procedures. Multidisciplinary technical team covering administrative, financial, and technical project management.

**Core pitch:** "We know EU project management consumes time and energy. Between technical reports, financial reports, and consortium coordination, entities lose focus on the science. We take on that weight — from GA to final deliverable — so you can focus on results."

## Architecture

### Agents (agents/)
Each agent is a Python module with a single responsibility:

- **alfred.py** — Orchestrator. Routes tasks to sub-agents, manages pipeline state, generates reports.
- **scout.py** — Market intelligence. Screens CORDIS for entities with EU projects, detects trigger events.
- **hunter.py** — Contact enrichment. Uses Apollo.io API to find decision-maker contacts with verified emails.
- **classifier.py** — Relationship classification. Assigns each contact a Tier (1-4) based on relationship history.
- **trojan_horse.py** — Value proposition generator. Creates the 8 required inputs for the outreach framework per contact.
- **messenger.py** — Email drafter. Generates personalized outreach emails using the 4-phase framework.

### Skills (skills/)
Reusable capabilities that agents call. Skills are stateless utility modules:

- **llm_client.py** — Claude API wrapper. Handles authentication, batching, error handling, retries.
- **apollo_api.py** — Apollo.io API wrapper. People search, company search, enrichment.
- **cordis_search.py** — CORDIS data access. Web search queries for project/entity information.
- **email_framework.py** — The 4-phase email structure template (Opening → Context → Trojan Horse → CTA).

### Data (data/)
- **contacts.db** — SQLite database. All contacts, interactions, pipeline state.
- **prompts/** — System prompts for each agent as separate .md files.

### Dashboard (dashboard/)
- **app.py** — Streamlit web application for live demo and pipeline visualization.

## Email Framework (MANDATORY for all outreach)

Every email follows this 4-phase structure. No exceptions.

### Phase 1 — Opening (1-2 sentences)
Break inertia. Do NOT start with "How are you?" or introduce yourself first.
- Warm: "Hola [Name], sé que ha pasado tiempo desde [project]. Quería compartir algo que creo le será útil."
- Cold: "Hola [Name], sé que no esperaba mi mensaje. Le robo 30 segundos para ver si tiene sentido hablar."

### Phase 2 — Context + Authority (2-3 sentences)
Demonstrate homework. Reference THEIR specific project, entity, or situation. Show expertise without making it about us.
- Warm: "Después de nuestra experiencia en [project], hemos identificado algunos patrones en proyectos similares que creo deberían conocer."
- Cold: "Vi que [trigger/situation]. Trabajamos con entidades similares en [sector] que enfrentaban [pain point]."

### Phase 3 — Trojan Horse (2-3 sentences)
Offer a SPECIFIC, TANGIBLE deliverable. Not a demo. Not a pitch. A gift.
- "Les hemos preparado [specific deliverable] que muestra [concrete benefit]. Es algo específico para su situación en [project/entity]."
- The Trojan Horse must: be concrete and tangible, demonstrate work already done, be specific to their situation, create curiosity, address their pain point.

### Phase 4 — CTA (1-2 sentences)
Sell the MEETING, not the service. Ask for 15 minutes only.
- "¿Tendría 15 minutos esta semana para repasarlo juntos?"

### Email Rules
- Subject: short, specific, curiosity-generating. Reference their project or entity.
- Length: 150-200 words MAX. Short paragraphs.
- Tone: peer-to-peer, professional but not corporate.
- NO bullet points. NO feature lists. NO generic subjects.
- Language: match prospect's country (ES, EN, FR, DE, IT, PT).

## Trojan Horse Framework — 8 Required Inputs Per Contact

Before drafting any email, generate these 8 inputs:

1. **Company** — Entity name and brief description
2. **Niche** — Their specific research area/sector
3. **Pain Point** — Specific problem they likely face based on role, project stage, entity type
4. **Trojan Horse** — Concrete deliverable to offer. Examples:
   - "A compliance risk map for project [X] based on current reporting timeline"
   - "A deliverables checklist for your next reporting period with common pitfalls"
   - "A financial justification diagnostic highlighting typical audit trigger areas"
5. **Concrete Benefit** — What they get from the meeting (specific, not vague)
6. **Social Proof** — Reference to similar entities/projects helped
7. **Contact Excuse** — Why reaching out NOW (trigger event, shared history, deadline)
8. **CTA Schedule** — Proposed timeframe for 15-minute call

## Contact Classification (Tiers)

- **Tier 1 — Active Partner:** Currently working together or project recently ended. Warm approach, reference shared experience directly.
- **Tier 2 — Past Partner:** Worked together, project ended or relationship is neutral. Re-engagement approach, "checking in" tone.
- **Tier 3 — Known Entity, New Contact:** We know the institution but not this person. Semi-warm, reference institutional relationship.
- **Tier 4 — Cold Prospect:** No prior relationship. Value-based outreach with trigger event context.

## Objection Handling Playbook

- "We have admin staff" → "We complement, not replace. We cover peaks and specialized tasks that require specialized knowledge."
- "Concerned about cost" → "Clients recover the cost by avoiding errors, delays, or penalties that cost much more long-term."
- "Prefer internal" → "Our experience curve across multiple programmes and calls saves significant time and risk."

## Ideal Client Profile (ICP)

**High-priority indicators:**
- 2+ active international projects
- SME/startup with limited admin staff
- Coordination role (highest management burden)
- First-time coordinator (no internal expertise)
- Approaching reporting deadline (10-14 months from project start)
- Has received negative EC feedback or audit flags
- Key admin staff recently left
- Budget flexibility for external services

**Low-priority:** Single national project, large internal support team.

## Technical Conventions

- Python 3.14
- API keys in .env file (ANTHROPIC_API_KEY, APOLLO_API_KEY)
- Use python-dotenv to load keys
- Use claude-sonnet-4-5 model for all LLM calls
- SQLite for data storage (contacts.db in data/)
- Error handling: log errors, continue processing remaining items
- Print progress updates during pipeline runs
- All file paths relative to project root
- Install packages with pip in the active venv

## Current Input Data

- PAST_PROJECTS_PARTNERS.xlsx — 3 sheets (REWEAVE, CIRIN, NanoBioClean), 39 partner entities
- Partners are laid out horizontally (every 3 columns = one partner, 13 rows of data per partner)
- 33 contacts have complete data (name + email), 6 need Apollo.io enrichment
- CRITICAL: Same entity may appear in multiple projects with DIFFERENT contacts. Keep contact-to-project mapping intact. Do NOT merge contacts from different research groups.

## Known Issues from v1

1. Entity-contact mapping errors — contacts from same entity but different projects were incorrectly merged
2. Some projects were proposals (not approved) but emails referenced implementation
3. Emails lacked the 4-phase structure defined above
4. No contact classification system
5. No Trojan Horse deliverables
6. No CRM integration (Monday.com — planned for Phase 2)
