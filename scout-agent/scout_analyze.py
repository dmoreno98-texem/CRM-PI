"""
SCOUT AGENT — Step 2: Analyze & Generate Prospect Lists
========================================================
Queries the local CORDIS database to identify high-priority prospects
based on trigger events you defined. Uses Claude to score and summarize.

Run this DAILY (or on demand) to get fresh prospect lists.

Usage:
    python scout_analyze.py
    python scout_analyze.py --country ES        # Filter by country
    python scout_analyze.py --min-score 70       # Only high-priority leads
    python scout_analyze.py --limit 50           # Limit output
"""

import os
import json
import sqlite3
import argparse
from datetime import datetime, timedelta
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()

# ============================================================
# CONFIGURATION
# ============================================================

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
DB_PATH = os.path.join(DATA_DIR, "cordis.db")

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# Today's date for trigger calculations
TODAY = datetime.now()


# ============================================================
# TRIGGER DETECTION QUERIES
# ============================================================

def get_db_connection():
    """Get a database connection with row factory."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def find_recently_signed_projects(conn, months_back=6):
    """
    TRIGGER: New GA signed → entity needs setup support
    Find projects that started recently (signed in last N months).
    These entities are in the early phase and may need help setting up
    their management processes.
    Priority: HIGH
    """
    cutoff_date = (TODAY - timedelta(days=months_back * 30)).strftime('%Y-%m-%d')
    
    cursor = conn.execute("""
        SELECT DISTINCT
            p.id as project_id,
            p.acronym,
            p.title,
            p.start_date,
            p.end_date,
            p.total_cost,
            p.ec_contribution,
            p.status,
            p.source,
            o.org_name,
            o.org_short_name,
            o.org_country,
            o.org_type,
            o.role,
            o.org_url
        FROM projects p
        JOIN organizations o ON p.id = o.project_id
        WHERE p.start_date >= ?
        AND p.status IN ('SIGNED', 'signed')
        ORDER BY p.start_date DESC, o.role ASC
    """, (cutoff_date,))
    
    return cursor.fetchall()


def find_approaching_reporting_deadlines(conn):
    """
    TRIGGER: Approaching reporting period
    Projects that are 10-14 months or 22-26 months from start date
    (typical first and second reporting periods in HE).
    Priority: HIGH
    """
    results = []
    
    for period_months_start, period_months_end, period_label in [
        (10, 14, "First Reporting Period"),
        (22, 26, "Second Reporting Period"),
        (34, 38, "Third Reporting Period")
    ]:
        cutoff_start = (TODAY - timedelta(days=period_months_end * 30)).strftime('%Y-%m-%d')
        cutoff_end = (TODAY - timedelta(days=period_months_start * 30)).strftime('%Y-%m-%d')
        
        cursor = conn.execute("""
            SELECT DISTINCT
                p.id as project_id,
                p.acronym,
                p.title,
                p.start_date,
                p.end_date,
                p.total_cost,
                p.ec_contribution,
                p.status,
                p.source,
                o.org_name,
                o.org_short_name,
                o.org_country,
                o.org_type,
                o.role,
                o.org_url,
                ? as trigger_detail
            FROM projects p
            JOIN organizations o ON p.id = o.project_id
            WHERE p.start_date BETWEEN ? AND ?
            AND p.status NOT IN ('CLOSED', 'TERMINATED', 'closed', 'terminated')
            ORDER BY p.start_date ASC
        """, (period_label, cutoff_start, cutoff_end))
        
        results.extend(cursor.fetchall())
    
    return results


def find_multi_project_entities(conn, min_projects=2):
    """
    TRIGGER: Entity with multiple active projects → capacity overload likely
    Find organizations that are participating in N+ active projects simultaneously.
    Priority: HIGH (especially if coordinator of any)
    """
    cursor = conn.execute("""
        SELECT 
            o.org_name,
            o.org_short_name,
            o.org_country,
            o.org_type,
            o.org_url,
            COUNT(DISTINCT o.project_id) as active_project_count,
            SUM(CASE WHEN o.role = 'coordinator' THEN 1 ELSE 0 END) as coordinator_count,
            GROUP_CONCAT(DISTINCT p.acronym) as project_acronyms,
            SUM(o.ec_contribution) as total_ec_funding
        FROM organizations o
        JOIN projects p ON o.project_id = p.id
        WHERE p.status NOT IN ('CLOSED', 'TERMINATED', 'closed', 'terminated')
        GROUP BY o.org_name
        HAVING COUNT(DISTINCT o.project_id) >= ?
        ORDER BY COUNT(DISTINCT o.project_id) DESC
    """, (min_projects,))
    
    return cursor.fetchall()


def find_first_time_coordinators(conn, months_back=24):
    """
    TRIGGER: First-time coordinator → no internal expertise
    Find organizations that are coordinating a Horizon Europe project
    but have never coordinated an H2020 project before.
    Priority: VERY HIGH
    """
    cursor = conn.execute("""
        SELECT 
            he_orgs.org_name,
            he_orgs.org_short_name,
            he_orgs.org_country,
            he_orgs.org_type,
            he_orgs.org_url,
            he_proj.id as project_id,
            he_proj.acronym,
            he_proj.title,
            he_proj.start_date,
            he_proj.end_date,
            he_proj.ec_contribution
        FROM organizations he_orgs
        JOIN projects he_proj ON he_orgs.project_id = he_proj.id
        WHERE he_orgs.role = 'coordinator'
        AND he_orgs.source = 'HE'
        AND he_proj.status NOT IN ('CLOSED', 'TERMINATED')
        AND he_orgs.org_name NOT IN (
            SELECT DISTINCT org_name 
            FROM organizations 
            WHERE role = 'coordinator' 
            AND source = 'H2020'
        )
        ORDER BY he_proj.start_date DESC
    """)
    
    return cursor.fetchall()


def find_sme_with_grants(conn):
    """
    TRIGGER: SME/startup with EU grant → minimal admin infrastructure
    SMEs (PRC type) participating in EU projects, especially as coordinators.
    Priority: HIGH
    """
    cursor = conn.execute("""
        SELECT 
            o.org_name,
            o.org_short_name,
            o.org_country,
            o.org_type,
            o.org_url,
            o.role,
            p.id as project_id,
            p.acronym,
            p.title,
            p.start_date,
            p.end_date,
            p.ec_contribution,
            p.total_cost
        FROM organizations o
        JOIN projects p ON o.project_id = p.id
        WHERE o.org_type = 'PRC'
        AND p.status NOT IN ('CLOSED', 'TERMINATED', 'closed', 'terminated')
        AND p.source = 'HE'
        ORDER BY o.role ASC, p.start_date DESC
    """)
    
    return cursor.fetchall()


def find_ending_projects_needing_final_reports(conn, months_ahead=6):
    """
    TRIGGER: Project ending soon → final reporting & audit preparation
    Projects ending in the next N months need final reports,
    which is often when entities realize they need help.
    Priority: HIGH
    """
    today_str = TODAY.strftime('%Y-%m-%d')
    cutoff_date = (TODAY + timedelta(days=months_ahead * 30)).strftime('%Y-%m-%d')
    
    cursor = conn.execute("""
        SELECT DISTINCT
            p.id as project_id,
            p.acronym,
            p.title,
            p.start_date,
            p.end_date,
            p.total_cost,
            p.ec_contribution,
            p.status,
            p.source,
            o.org_name,
            o.org_short_name,
            o.org_country,
            o.org_type,
            o.role,
            o.org_url
        FROM projects p
        JOIN organizations o ON p.id = o.project_id
        WHERE p.end_date BETWEEN ? AND ?
        AND p.status NOT IN ('CLOSED', 'TERMINATED', 'closed', 'terminated')
        ORDER BY p.end_date ASC
    """, (today_str, cutoff_date))
    
    return cursor.fetchall()


# ============================================================
# PROSPECT SCORING
# ============================================================

def score_prospect(entity_data):
    """
    Score a prospect 0-100 based on trigger signals.
    Higher score = higher priority for outreach.
    
    Scoring factors:
    - Trigger type strength (0-40)
    - Entity type fit (0-20)
    - Role in project (0-15)
    - Project size (0-15)
    - Number of active projects (0-10)
    """
    score = 0
    reasons = []
    
    # Trigger type
    triggers = entity_data.get('triggers', [])
    trigger_scores = {
        'first_time_coordinator': 40,
        'recently_signed': 30,
        'approaching_reporting': 35,
        'multi_project_overload': 30,
        'sme_with_grant': 25,
        'ending_soon': 30
    }
    
    max_trigger_score = 0
    for trigger in triggers:
        t_score = trigger_scores.get(trigger['type'], 10)
        if t_score > max_trigger_score:
            max_trigger_score = t_score
            reasons.append(trigger['description'])
    score += max_trigger_score
    
    # Entity type fit
    org_type = entity_data.get('org_type', '')
    type_scores = {
        'PRC': 20,   # SMEs — highest need, least internal support
        'REC': 15,   # Research centers — good fit
        'HES': 12,   # Universities — have some internal support but often overwhelmed
        'OTH': 10,
        'PUB': 8     # Public bodies — usually have admin support
    }
    score += type_scores.get(org_type, 5)
    
    # Role in project
    if entity_data.get('is_coordinator', False):
        score += 15
        reasons.append("Coordinator role (highest management burden)")
    else:
        score += 5
    
    # Project size (EC contribution)
    ec_contribution = entity_data.get('max_ec_contribution', 0)
    if ec_contribution > 5000000:
        score += 15
        reasons.append(f"Large project (€{ec_contribution:,.0f} EC contribution)")
    elif ec_contribution > 2000000:
        score += 12
    elif ec_contribution > 500000:
        score += 8
    else:
        score += 4
    
    # Multiple active projects
    project_count = entity_data.get('active_project_count', 1)
    if project_count >= 5:
        score += 10
        reasons.append(f"Managing {project_count} active projects simultaneously")
    elif project_count >= 3:
        score += 7
        reasons.append(f"Managing {project_count} active projects")
    elif project_count >= 2:
        score += 4
    
    return min(score, 100), reasons


# ============================================================
# PROSPECT AGGREGATION
# ============================================================

def aggregate_prospects(conn, country_filter=None):
    """
    Run all trigger queries and aggregate results by entity.
    Returns a list of prospect dicts, each with all known information.
    """
    print("\n[1/6] Finding recently signed projects...")
    recently_signed = find_recently_signed_projects(conn)
    print(f"  → {len(recently_signed)} entries found")
    
    print("[2/6] Finding approaching reporting deadlines...")
    approaching_reports = find_approaching_reporting_deadlines(conn)
    print(f"  → {len(approaching_reports)} entries found")
    
    print("[3/6] Finding multi-project entities...")
    multi_project = find_multi_project_entities(conn, min_projects=3)
    print(f"  → {len(multi_project)} entities found")
    
    print("[4/6] Finding first-time coordinators...")
    first_time = find_first_time_coordinators(conn)
    print(f"  → {len(first_time)} entries found")
    
    print("[5/6] Finding SMEs with grants...")
    smes = find_sme_with_grants(conn)
    print(f"  → {len(smes)} entries found")
    
    print("[6/6] Finding projects ending soon...")
    ending = find_ending_projects_needing_final_reports(conn)
    print(f"  → {len(ending)} entries found")
    
    # Aggregate by entity name
    entities = {}
    
    def add_entity(org_name, org_data, trigger_type, trigger_desc, project_info=None):
        if not org_name or org_name.strip() == '':
            return
            
        key = org_name.strip().upper()  # Normalize for deduplication
        
        if key not in entities:
            entities[key] = {
                'org_name': org_name.strip(),
                'org_short_name': org_data.get('org_short_name', ''),
                'org_country': org_data.get('org_country', ''),
                'org_type': org_data.get('org_type', ''),
                'org_url': org_data.get('org_url', ''),
                'is_coordinator': False,
                'triggers': [],
                'projects': [],
                'active_project_count': 1,
                'max_ec_contribution': 0
            }
        
        entity = entities[key]
        
        # Add trigger (avoid duplicates)
        trigger_exists = any(
            t['type'] == trigger_type and t.get('project_id') == (project_info or {}).get('project_id')
            for t in entity['triggers']
        )
        if not trigger_exists:
            trigger = {'type': trigger_type, 'description': trigger_desc}
            if project_info:
                trigger['project_id'] = project_info.get('project_id', '')
                trigger['project_acronym'] = project_info.get('acronym', '')
            entity['triggers'].append(trigger)
        
        # Add project info
        if project_info:
            proj_id = project_info.get('project_id', '')
            if proj_id and proj_id not in [p.get('project_id') for p in entity['projects']]:
                entity['projects'].append(project_info)
            
            ec = project_info.get('ec_contribution', 0)
            if ec and ec > entity['max_ec_contribution']:
                entity['max_ec_contribution'] = ec
        
        # Update coordinator flag
        if org_data.get('role', '') == 'coordinator':
            entity['is_coordinator'] = True
    
    # Process recently signed projects
    for row in recently_signed:
        add_entity(
            row['org_name'],
            dict(row),
            'recently_signed',
            f"New project {row['acronym']} started {row['start_date']}",
            {'project_id': row['project_id'], 'acronym': row['acronym'],
             'title': row['title'], 'start_date': row['start_date'],
             'end_date': row['end_date'], 'ec_contribution': row['ec_contribution']}
        )
    
    # Process approaching reporting
    for row in approaching_reports:
        add_entity(
            row['org_name'],
            dict(row),
            'approaching_reporting',
            f"{row['trigger_detail']} approaching for project {row['acronym']}",
            {'project_id': row['project_id'], 'acronym': row['acronym'],
             'title': row['title'], 'start_date': row['start_date'],
             'end_date': row['end_date'], 'ec_contribution': row['ec_contribution']}
        )
    
    # Process multi-project entities
    for row in multi_project:
        add_entity(
            row['org_name'],
            dict(row),
            'multi_project_overload',
            f"Managing {row['active_project_count']} active projects ({row['coordinator_count']} as coordinator)",
            None
        )
        entities[row['org_name'].strip().upper()]['active_project_count'] = row['active_project_count']
    
    # Process first-time coordinators
    for row in first_time:
        add_entity(
            row['org_name'],
            dict(row),
            'first_time_coordinator',
            f"First-time coordinator of HE project {row['acronym']}",
            {'project_id': row['project_id'], 'acronym': row['acronym'],
             'title': row['title'], 'start_date': row['start_date'],
             'end_date': row['end_date'], 'ec_contribution': row['ec_contribution']}
        )
        entities[row['org_name'].strip().upper()]['is_coordinator'] = True
    
    # Process SMEs
    for row in smes:
        add_entity(
            row['org_name'],
            dict(row),
            'sme_with_grant',
            f"SME participating in HE project {row['acronym']}",
            {'project_id': row['project_id'], 'acronym': row['acronym'],
             'title': row['title'], 'start_date': row['start_date'],
             'end_date': row['end_date'], 'ec_contribution': row['ec_contribution']}
        )
    
    # Process ending projects
    for row in ending:
        add_entity(
            row['org_name'],
            dict(row),
            'ending_soon',
            f"Project {row['acronym']} ending {row['end_date']} — final report needed",
            {'project_id': row['project_id'], 'acronym': row['acronym'],
             'title': row['title'], 'start_date': row['start_date'],
             'end_date': row['end_date'], 'ec_contribution': row['ec_contribution']}
        )
    
    # Score all entities
    prospects = []
    for key, entity in entities.items():
        # Apply country filter if specified
        if country_filter and entity['org_country'] != country_filter.upper():
            continue
        
        score, reasons = score_prospect(entity)
        entity['score'] = score
        entity['score_reasons'] = reasons
        prospects.append(entity)
    
    # Sort by score descending
    prospects.sort(key=lambda x: x['score'], reverse=True)
    
    return prospects


# ============================================================
# CLAUDE-POWERED PROSPECT SUMMARY
# ============================================================

def generate_ai_summary(prospects, top_n=20):
    """
    Use Claude to generate a strategic summary of the top prospects,
    including personalized outreach angles for each.
    """
    print(f"\nGenerating AI-powered analysis for top {top_n} prospects...")
    
    # Prepare prospect data for Claude (only top N to stay within context)
    prospect_summaries = []
    for p in prospects[:top_n]:
        summary = {
            'name': p['org_name'],
            'country': p['org_country'],
            'type': p['org_type'],
            'score': p['score'],
            'is_coordinator': p['is_coordinator'],
            'active_projects': p['active_project_count'],
            'triggers': [t['description'] for t in p['triggers'][:3]],
            'projects': [
                {'acronym': proj['acronym'], 'title': proj.get('title', '')[:100]}
                for proj in p['projects'][:3]
            ]
        }
        prospect_summaries.append(summary)
    
    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=4096,
        temperature=0,
        system="""You are Scout, an AI sales intelligence analyst for an EU R&D project management consultancy.

Your job is to analyze prospect data from CORDIS and generate actionable sales intelligence.

The service you're selling: Comprehensive EU project management — from Grant Agreement signing to final deliverables and audits. Flexible engagement models (full management or hourly packages). 10+ years experience with Horizon Europe, H2020, PRIMA, Interreg, EIC. Expert in Funding & Tenders Portal, SyGMa, ECAS, and all EC platforms.

For each prospect, provide:
1. A one-sentence "outreach angle" — the specific pain point to lead with
2. The recommended urgency level (IMMEDIATE, THIS_WEEK, THIS_MONTH)
3. The recommended first outreach channel (EMAIL, LINKEDIN, PHONE)

Be specific — reference their actual project names and trigger events. Write in a direct, actionable style. No fluff.""",
        messages=[{
            "role": "user",
            "content": f"""Analyze these top {top_n} prospects and provide outreach recommendations.

PROSPECT DATA:
{json.dumps(prospect_summaries, indent=2, ensure_ascii=False)}

For each prospect, output a JSON array with objects containing:
- "name": entity name
- "outreach_angle": specific personalized message angle
- "urgency": IMMEDIATE | THIS_WEEK | THIS_MONTH
- "channel": EMAIL | LINKEDIN | PHONE
- "language": recommended outreach language (EN, ES, FR, DE, IT, PT etc.)

Return ONLY the JSON array, no other text."""
        }]
    )
    
    # Parse Claude's response
    try:
        ai_text = response.content[0].text.strip()
        # Clean potential markdown formatting
        if ai_text.startswith("```"):
            ai_text = ai_text.split("\n", 1)[1]
            ai_text = ai_text.rsplit("```", 1)[0]
        
        recommendations = json.loads(ai_text)
        return recommendations
    except (json.JSONDecodeError, IndexError) as e:
        print(f"  Warning: Could not parse AI response as JSON: {e}")
        print(f"  Raw response: {response.content[0].text[:500]}")
        return None


# ============================================================
# OUTPUT GENERATION
# ============================================================

def save_prospect_list(prospects, ai_recommendations=None, filename=None):
    """Save the prospect list as a structured JSON file and a readable summary."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    if not filename:
        filename = f"prospects_{TODAY.strftime('%Y%m%d_%H%M%S')}"
    
    # Save full JSON
    json_path = os.path.join(OUTPUT_DIR, f"{filename}.json")
    
    # Merge AI recommendations if available
    if ai_recommendations:
        rec_map = {r['name']: r for r in ai_recommendations if isinstance(r, dict)}
        for p in prospects:
            rec = rec_map.get(p['org_name'], {})
            p['ai_outreach_angle'] = rec.get('outreach_angle', '')
            p['ai_urgency'] = rec.get('urgency', '')
            p['ai_channel'] = rec.get('channel', '')
            p['ai_language'] = rec.get('language', '')
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(prospects, f, indent=2, ensure_ascii=False, default=str)
    
    print(f"\n✓ Full prospect data saved to: {json_path}")
    
    # Save readable summary
    summary_path = os.path.join(OUTPUT_DIR, f"{filename}_summary.txt")
    
    with open(summary_path, 'w', encoding='utf-8') as f:
        f.write("=" * 70 + "\n")
        f.write(f"SCOUT AGENT — Prospect Report\n")
        f.write(f"Generated: {TODAY.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Total prospects: {len(prospects)}\n")
        f.write("=" * 70 + "\n\n")
        
        # Summary stats
        high_priority = len([p for p in prospects if p['score'] >= 70])
        medium_priority = len([p for p in prospects if 40 <= p['score'] < 70])
        low_priority = len([p for p in prospects if p['score'] < 40])
        
        f.write(f"Priority Breakdown:\n")
        f.write(f"  🔴 HIGH (70+):   {high_priority}\n")
        f.write(f"  🟡 MEDIUM (40-69): {medium_priority}\n")
        f.write(f"  🟢 LOW (<40):    {low_priority}\n\n")
        
        # Top prospects detail
        f.write("-" * 70 + "\n")
        f.write("TOP PROSPECTS\n")
        f.write("-" * 70 + "\n\n")
        
        for i, p in enumerate(prospects[:50], 1):
            priority_emoji = "🔴" if p['score'] >= 70 else ("🟡" if p['score'] >= 40 else "🟢")
            
            f.write(f"{i}. {priority_emoji} [{p['score']}/100] {p['org_name']}\n")
            f.write(f"   Country: {p['org_country']} | Type: {p['org_type']}")
            f.write(f" | Coordinator: {'Yes' if p['is_coordinator'] else 'No'}\n")
            
            if p.get('org_url'):
                f.write(f"   Web: {p['org_url']}\n")
            
            f.write(f"   Active projects: {p['active_project_count']}\n")
            
            # Triggers
            for trigger in p['triggers'][:3]:
                f.write(f"   → {trigger['description']}\n")
            
            # AI recommendation
            if p.get('ai_outreach_angle'):
                f.write(f"   📧 Outreach: {p['ai_outreach_angle']}\n")
                f.write(f"   ⏰ Urgency: {p.get('ai_urgency', 'N/A')}")
                f.write(f" | Channel: {p.get('ai_channel', 'N/A')}")
                f.write(f" | Language: {p.get('ai_language', 'N/A')}\n")
            
            # Projects
            for proj in p['projects'][:2]:
                f.write(f"   📋 Project: {proj.get('acronym', 'N/A')}")
                f.write(f" ({proj.get('start_date', '?')} → {proj.get('end_date', '?')})")
                if proj.get('ec_contribution'):
                    f.write(f" | EC: €{proj['ec_contribution']:,.0f}")
                f.write(f"\n")
            
            f.write("\n")
    
    print(f"✓ Readable summary saved to: {summary_path}")
    
    return json_path, summary_path


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(description='Scout Agent — Generate prospect lists from CORDIS data')
    parser.add_argument('--country', type=str, help='Filter by country code (e.g., ES, DE, FR)')
    parser.add_argument('--min-score', type=int, default=0, help='Minimum prospect score (0-100)')
    parser.add_argument('--limit', type=int, default=200, help='Maximum number of prospects')
    parser.add_argument('--no-ai', action='store_true', help='Skip AI analysis (faster, no API cost)')
    args = parser.parse_args()
    
    print("=" * 60)
    print("SCOUT AGENT — Prospect Analysis")
    print(f"Date: {TODAY.strftime('%Y-%m-%d %H:%M:%S')}")
    if args.country:
        print(f"Country filter: {args.country.upper()}")
    print("=" * 60)
    
    # Check database exists
    if not os.path.exists(DB_PATH):
        print(f"\n✗ Database not found at {DB_PATH}")
        print("  Run 'python scout_download.py' first to download CORDIS data.")
        return
    
    # Connect and analyze
    conn = get_db_connection()
    
    print("\nRunning trigger detection queries...")
    prospects = aggregate_prospects(conn, country_filter=args.country)
    
    # Apply filters
    if args.min_score > 0:
        prospects = [p for p in prospects if p['score'] >= args.min_score]
    
    prospects = prospects[:args.limit]
    
    print(f"\n{'=' * 60}")
    print(f"RESULTS: {len(prospects)} prospects identified")
    print(f"{'=' * 60}")
    
    if not prospects:
        print("No prospects found matching your criteria.")
        conn.close()
        return
    
    # Quick preview
    print(f"\nTop 10 prospects preview:")
    print(f"{'Score':<6} {'Entity':<45} {'Country':<8} {'Type':<6}")
    print("-" * 65)
    for p in prospects[:10]:
        name = p['org_name'][:43]
        print(f"{p['score']:<6} {name:<45} {p['org_country']:<8} {p['org_type']:<6}")
    
    # AI analysis (optional)
    ai_recommendations = None
    if not args.no_ai:
        ai_recommendations = generate_ai_summary(prospects, top_n=min(20, len(prospects)))
    
    # Save output
    country_suffix = f"_{args.country.upper()}" if args.country else ""
    filename = f"prospects_{TODAY.strftime('%Y%m%d')}{country_suffix}"
    
    json_path, summary_path = save_prospect_list(
        prospects, ai_recommendations, filename
    )
    
    conn.close()
    
    print(f"\n{'=' * 60}")
    print("SCOUT AGENT — Complete")
    print(f"{'=' * 60}")
    print(f"Prospects found: {len(prospects)}")
    print(f"High priority (70+): {len([p for p in prospects if p['score'] >= 70])}")
    print(f"JSON output: {json_path}")
    print(f"Summary: {summary_path}")
    print(f"\nNext step: Review the summary file, then pass to Hunter agent for contact enrichment.")


if __name__ == "__main__":
    main()
