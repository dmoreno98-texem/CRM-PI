"""
SCOUT AGENT — Step 1: Download & Parse CORDIS Data
===================================================
Downloads the full Horizon Europe dataset from data.europa.eu
and parses it into a local SQLite database for fast querying.

Run this ONCE to set up your local data. Then run scout_analyze.py daily.

Usage:
    python scout_download.py
"""

import os
import io
import csv
import sqlite3
import zipfile
import requests
from datetime import datetime

# ============================================================
# CONFIGURATION
# ============================================================

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
DB_PATH = os.path.join(DATA_DIR, "cordis.db")

# These are the official CORDIS bulk download URLs from data.europa.eu
# They contain ALL Horizon Europe projects and organizations
CORDIS_HE_PROJECTS_CSV = "https://cordis.europa.eu/data/cordis-HORIZONprojects.csv"
CORDIS_HE_ORGANIZATIONS_CSV = "https://cordis.europa.eu/data/cordis-HORIZONorganizations.csv"

# Also grab Horizon 2020 — many of these projects are still active
# and entities may need help with final reports/audits
CORDIS_H2020_PROJECTS_CSV = "https://cordis.europa.eu/data/cordis-h2020projects.csv"
CORDIS_H2020_ORGANIZATIONS_CSV = "https://cordis.europa.eu/data/cordis-h2020organizations.csv"


def ensure_data_dir():
    """Create data directory if it doesn't exist."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(os.path.join(os.path.dirname(__file__), "output"), exist_ok=True)


def download_csv(url, label):
    """Download a CSV file from CORDIS. Returns the text content."""
    print(f"  Downloading {label}...")
    print(f"  URL: {url}")
    
    try:
        response = requests.get(url, timeout=120)
        response.raise_for_status()
        print(f"  ✓ Downloaded ({len(response.content) / 1024 / 1024:.1f} MB)")
        return response.text
    except requests.exceptions.RequestException as e:
        print(f"  ✗ Failed to download: {e}")
        print(f"  → Try downloading manually from: {url}")
        print(f"  → Save it to: {DATA_DIR}/")
        return None


def create_database():
    """Create the SQLite database with the right schema."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Projects table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            acronym TEXT,
            status TEXT,
            title TEXT,
            start_date TEXT,
            end_date TEXT,
            total_cost REAL,
            ec_contribution REAL,
            call_identifier TEXT,
            funding_scheme TEXT,
            coordinator TEXT,
            coordinator_country TEXT,
            participants TEXT,
            participant_countries TEXT,
            programme TEXT,
            topics TEXT,
            objective TEXT,
            source TEXT  -- 'HE' or 'H2020'
        )
    """)
    
    # Organizations table  
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT,
            project_acronym TEXT,
            role TEXT,  -- 'coordinator' or 'participant'
            org_name TEXT,
            org_short_name TEXT,
            org_country TEXT,
            org_type TEXT,  -- HES, REC, PRC, OTH etc.
            ec_contribution REAL,
            net_contribution REAL,
            total_cost REAL,
            org_city TEXT,
            org_street TEXT,
            org_postcode TEXT,
            org_url TEXT,
            source TEXT  -- 'HE' or 'H2020'
        )
    """)
    
    # Create indexes for fast querying
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_status ON projects(status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_start ON projects(start_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_end ON projects(end_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proj_source ON projects(source)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_org_name ON organizations(org_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_org_country ON organizations(org_country)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_org_role ON organizations(role)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_org_type ON organizations(org_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_org_project ON organizations(project_id)")
    
    conn.commit()
    return conn


def parse_and_insert_projects(conn, csv_text, source_label):
    """Parse a CORDIS projects CSV and insert into database."""
    cursor = conn.cursor()
    reader = csv.DictReader(io.StringIO(csv_text), delimiter=';')
    
    count = 0
    skipped = 0
    
    for row in reader:
        try:
            # CORDIS CSV columns vary slightly between HE and H2020
            # We normalize the field names
            project_id = row.get('id', row.get('projectID', '')).strip()
            
            if not project_id:
                skipped += 1
                continue
            
            cursor.execute("""
                INSERT OR REPLACE INTO projects 
                (id, acronym, status, title, start_date, end_date, 
                 total_cost, ec_contribution, call_identifier, funding_scheme,
                 coordinator, coordinator_country, participants, participant_countries,
                 programme, topics, objective, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                project_id,
                row.get('acronym', '').strip(),
                row.get('status', '').strip(),
                row.get('title', '').strip(),
                row.get('startDate', '').strip(),
                row.get('endDate', '').strip(),
                float(row.get('totalCost', '0').replace(',', '.') or 0),
                float(row.get('ecMaxContribution', row.get('ecContribution', '0')).replace(',', '.') or 0),
                row.get('call', row.get('callIdentifier', '')).strip(),
                row.get('fundingScheme', row.get('legalBasis', '')).strip(),
                row.get('coordinator', row.get('coordinatorName', '')).strip(),
                row.get('coordinatorCountry', '').strip(),
                row.get('participants', '').strip(),
                row.get('participantCountries', '').strip(),
                row.get('programme', '').strip(),
                row.get('topics', '').strip(),
                row.get('objective', '').strip()[:5000],  # Truncate very long objectives
                source_label
            ))
            count += 1
            
            if count % 1000 == 0:
                print(f"    ... {count} projects inserted")
                
        except Exception as e:
            skipped += 1
            if skipped <= 3:
                print(f"    Warning: Skipped row due to error: {e}")
    
    conn.commit()
    print(f"  ✓ Inserted {count} {source_label} projects (skipped {skipped})")
    return count


def parse_and_insert_organizations(conn, csv_text, source_label):
    """Parse a CORDIS organizations CSV and insert into database."""
    cursor = conn.cursor()
    reader = csv.DictReader(io.StringIO(csv_text), delimiter=';')
    
    count = 0
    skipped = 0
    
    for row in reader:
        try:
            project_id = row.get('projectID', row.get('id', '')).strip()
            
            if not project_id:
                skipped += 1
                continue
            
            cursor.execute("""
                INSERT INTO organizations 
                (project_id, project_acronym, role, org_name, org_short_name,
                 org_country, org_type, ec_contribution, net_contribution, total_cost,
                 org_city, org_street, org_postcode, org_url, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                project_id,
                row.get('projectAcronym', row.get('acronym', '')).strip(),
                row.get('role', '').strip().lower(),
                row.get('name', row.get('organisationName', '')).strip(),
                row.get('shortName', '').strip(),
                row.get('country', row.get('organisationCountry', '')).strip(),
                row.get('activityType', row.get('organisationType', '')).strip(),
                float(row.get('ecContribution', '0').replace(',', '.') or 0),
                float(row.get('netEcContribution', '0').replace(',', '.') or 0),
                float(row.get('totalCost', '0').replace(',', '.') or 0),
                row.get('city', row.get('organisationCity', '')).strip(),
                row.get('street', row.get('organisationStreet', '')).strip(),
                row.get('postCode', row.get('organisationPostalCode', '')).strip(),
                row.get('organizationUrl', row.get('organisationUrl', '')).strip(),
                source_label
            ))
            count += 1
            
            if count % 5000 == 0:
                print(f"    ... {count} organizations inserted")
                
        except Exception as e:
            skipped += 1
            if skipped <= 3:
                print(f"    Warning: Skipped row due to error: {e}")
    
    conn.commit()
    print(f"  ✓ Inserted {count} {source_label} organizations (skipped {skipped})")
    return count


def print_database_summary(conn):
    """Print a summary of what's in the database."""
    cursor = conn.cursor()
    
    print("\n" + "=" * 60)
    print("DATABASE SUMMARY")
    print("=" * 60)
    
    # Total counts
    cursor.execute("SELECT COUNT(*) FROM projects")
    total_projects = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM organizations")
    total_orgs = cursor.fetchone()[0]
    
    print(f"\nTotal projects: {total_projects:,}")
    print(f"Total organization entries: {total_orgs:,}")
    
    # By source
    cursor.execute("SELECT source, COUNT(*) FROM projects GROUP BY source")
    print("\nProjects by programme:")
    for source, count in cursor.fetchall():
        print(f"  {source}: {count:,}")
    
    # By status
    cursor.execute("SELECT status, COUNT(*) FROM projects GROUP BY status ORDER BY COUNT(*) DESC")
    print("\nProjects by status:")
    for status, count in cursor.fetchall():
        print(f"  {status}: {count:,}")
    
    # Organizations by type
    cursor.execute("""
        SELECT org_type, COUNT(DISTINCT org_name) 
        FROM organizations 
        GROUP BY org_type 
        ORDER BY COUNT(DISTINCT org_name) DESC
        LIMIT 10
    """)
    print("\nUnique organizations by type:")
    type_labels = {
        'HES': 'Higher Education (HES)',
        'REC': 'Research Center (REC)',
        'PRC': 'Private Company (PRC)',
        'OTH': 'Other (OTH)',
        'PUB': 'Public Body (PUB)'
    }
    for org_type, count in cursor.fetchall():
        label = type_labels.get(org_type, org_type)
        print(f"  {label}: {count:,}")
    
    # Top countries
    cursor.execute("""
        SELECT org_country, COUNT(DISTINCT org_name)
        FROM organizations
        WHERE org_country != ''
        GROUP BY org_country
        ORDER BY COUNT(DISTINCT org_name) DESC
        LIMIT 15
    """)
    print("\nTop 15 countries by unique organizations:")
    for country, count in cursor.fetchall():
        print(f"  {country}: {count:,}")
    
    # Date range
    cursor.execute("SELECT MIN(start_date), MAX(start_date) FROM projects WHERE start_date != ''")
    min_date, max_date = cursor.fetchone()
    print(f"\nProject start date range: {min_date} to {max_date}")
    
    print("\n" + "=" * 60)
    print(f"Database saved to: {DB_PATH}")
    print(f"Database size: {os.path.getsize(DB_PATH) / 1024 / 1024:.1f} MB")
    print("=" * 60)


def main():
    print("=" * 60)
    print("SCOUT AGENT — CORDIS Data Download")
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    
    ensure_data_dir()
    
    # Create/connect to database
    print("\n[1/5] Setting up database...")
    conn = create_database()
    
    # Download and parse Horizon Europe projects
    print("\n[2/5] Horizon Europe Projects...")
    he_projects_csv = download_csv(CORDIS_HE_PROJECTS_CSV, "HE Projects")
    if he_projects_csv:
        parse_and_insert_projects(conn, he_projects_csv, "HE")
    
    # Download and parse Horizon Europe organizations
    print("\n[3/5] Horizon Europe Organizations...")
    he_orgs_csv = download_csv(CORDIS_HE_ORGANIZATIONS_CSV, "HE Organizations")
    if he_orgs_csv:
        parse_and_insert_organizations(conn, he_orgs_csv, "HE")
    
    # Download and parse H2020 projects (many still active for final reports)
    print("\n[4/5] Horizon 2020 Projects...")
    h2020_projects_csv = download_csv(CORDIS_H2020_PROJECTS_CSV, "H2020 Projects")
    if h2020_projects_csv:
        parse_and_insert_projects(conn, h2020_projects_csv, "H2020")
    
    # Download and parse H2020 organizations
    print("\n[5/5] Horizon 2020 Organizations...")
    h2020_orgs_csv = download_csv(CORDIS_H2020_ORGANIZATIONS_CSV, "H2020 Organizations")
    if h2020_orgs_csv:
        parse_and_insert_organizations(conn, h2020_orgs_csv, "H2020")
    
    # Summary
    print_database_summary(conn)
    conn.close()
    
    print("\n✓ Done! Run 'python scout_analyze.py' to generate your first prospect list.")


if __name__ == "__main__":
    main()
