# SCOUT AGENT — EU Funding Prospect Intelligence

Part of the **Alfred SDR** system. Scout monitors CORDIS data to identify
entities that need EU project management services, scores them by priority,
and generates actionable prospect lists with AI-powered outreach recommendations.

## Quick Start

```bash
# 1. Navigate to the scout-agent folder
cd scout-agent

# 2. Create and activate virtual environment (if not using project-alfred's)
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Mac/Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create .env file with your API key
#    Create a file called .env with:
#    ANTHROPIC_API_KEY=sk-ant-api03-your-key-here

# 5. Download CORDIS data (run ONCE — takes 2-5 minutes)
python scout_download.py

# 6. Generate prospect list (run DAILY or on demand)
python scout_analyze.py
```

## Usage Options

```bash
# Full analysis with AI recommendations
python scout_analyze.py

# Filter by country
python scout_analyze.py --country ES
python scout_analyze.py --country DE

# Only high-priority leads
python scout_analyze.py --min-score 70

# Quick run without AI analysis (no API cost)
python scout_analyze.py --no-ai

# Combine filters
python scout_analyze.py --country FR --min-score 50 --limit 30
```

## Output Files

After running `scout_analyze.py`, check the `output/` folder:

- `prospects_YYYYMMDD.json` — Full structured data (for other agents)
- `prospects_YYYYMMDD_summary.txt` — Human-readable report (for your review)

## Trigger Events Detected

Scout identifies six types of trigger events:

1. **Recently Signed** — New GA signed in last 6 months → need setup support
2. **Approaching Reporting** — 1st/2nd/3rd reporting period coming up
3. **Multi-Project Overload** — Entity managing 3+ projects simultaneously
4. **First-Time Coordinator** — Coordinating HE without H2020 coord experience
5. **SME with Grant** — Private company with limited admin infrastructure
6. **Ending Soon** — Project ending in next 6 months → final report needed

## Scoring System (0-100)

- Trigger strength: 0-40 points
- Entity type fit: 0-20 points (SMEs score highest)
- Coordinator role: 0-15 points
- Project size: 0-15 points
- Number of active projects: 0-10 points

## Architecture

```
scout_download.py    →  Downloads CORDIS CSV data → SQLite database
                         (run once, update weekly)

scout_analyze.py     →  Queries database for trigger events
                     →  Aggregates by entity, removes duplicates
                     →  Scores each prospect 0-100
                     →  Uses Claude to generate outreach angles
                     →  Saves JSON + summary to output/
```

## Next: Hunter Agent

The prospect JSON output feeds directly into the Hunter agent (Sprint 2),
which enriches each prospect with:
- Decision-maker names and roles
- Email addresses
- LinkedIn profiles
- Phone numbers
