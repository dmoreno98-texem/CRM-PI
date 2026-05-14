# Classifier — System Reference

The classifier assigns each contact a tier (1-4) based on the source of the lead and any
prior relationship history. Logic is deterministic; this file is the single source of
truth for the rules.

## Sources

| source value     | meaning                                                            |
|------------------|--------------------------------------------------------------------|
| `partner_excel`  | Came from the past-projects partner workbook (we worked together). |
| `boss_excel`     | Came from a list maintained by the founder — known entity, new contact. |
| `apollo`         | Pulled from Apollo.io — no prior relationship.                     |
| `cordis`         | Pulled from CORDIS via the scout — no prior relationship.          |
| `manual`         | Entered manually — defaults to cold unless relationship is given.  |

## Tier Rules

- **Tier 1 — Active Partner**
  - `source == "partner_excel"` AND `relationship_quality` contains any positive term
    (`good`, `excellent`, `great`, `strong`).
  - Approach: warm. Reference the shared project directly.

- **Tier 2 — Past Partner**
  - `source == "partner_excel"` AND relationship_quality is missing, neutral, or
    self-described as "new / raw / first collaboration".
  - Approach: re-engagement. "Checking in" tone, reference past collaboration.

- **Tier 3 — Known Entity, New Contact**
  - `source == "boss_excel"`.
  - Approach: semi-warm. Reference the institutional relationship, introduce yourself.

- **Tier 4 — Cold Prospect**
  - `source` in (`apollo`, `cordis`, `manual`) with no relationship history.
  - Approach: value-based. Reference a trigger event or sector pain point.

## Priority Score (1-10)

Deterministic. Computed alongside the tier assignment.

- Base by tier: T1 = 7, T2 = 5, T3 = 4, T4 = 2.
- +2 if `their_role` or `contact_role` contains "coordinator".
- +1 if it contains "wp leader" or "work package leader".
- +1 if `entity_name` looks like a research institute / university (matches one of:
  university, universitat, universidad, universita, institut, institute, research,
  center, centre).
- Clamp to [1, 10].

## Output fields added to each contact

- `tier` — int 1..4
- `tier_label` — string ("Active Partner", "Past Partner", "Known Entity, New Contact", "Cold Prospect")
- `outreach_approach` — short string describing the recommended approach
- `priority_score` — int 1..10
