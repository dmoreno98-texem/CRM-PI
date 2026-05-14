"""
Design tokens + small reusable HTML helpers for the dashboard.

Light theme, green accent (#81B900). All inline styles live here so pages
stay readable.
"""

from __future__ import annotations

# --- Design tokens ---------------------------------------------------------

PRIMARY = "#81B900"
PRIMARY_DARK = "#6A9A00"
PRIMARY_SOFT = "#E8F2D1"   # very light green for soft fills

BG = "#FFFFFF"
BG_SECONDARY = "#F5F5F5"
BORDER = "#E0E0E0"
BORDER_STRONG = "#CCCCCC"

TEXT = "#1a1a1a"
TEXT_SECONDARY = "#666666"
TEXT_MUTED = "#999999"

SUCCESS = "#10B981"
INFO = "#3B82F6"
WARNING = "#F59E0B"
DANGER = "#EF4444"
NEUTRAL = "#9CA3AF"

# --- Tier colors -----------------------------------------------------------

TIER_COLORS = {
    1: PRIMARY,    # Active partner
    2: INFO,       # Past partner
    3: WARNING,    # Known entity, new contact
    4: DANGER,     # Cold prospect
}

# --- Pipeline stage colors (light → dark green progression for active stages) -

STAGE_ORDER = [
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

ACTIVE_STAGES = STAGE_ORDER[:6]
TERMINAL_STAGES = STAGE_ORDER[6:]

STAGE_LABELS = {
    "IDENTIFIED":        "Identified",
    "OUTREACH_SENT":     "Outreach Sent",
    "RESPONDED":         "Responded",
    "QUALIFYING":        "Qualifying",
    "MEETING_SCHEDULED": "Meeting Scheduled",
    "PROPOSAL_SENT":     "Proposal Sent",
    "CLOSED_WON":        "Closed — Won",
    "CLOSED_LOST":       "Closed — Lost",
    "NURTURE":           "Nurture",
}

STAGE_COLORS = {
    "IDENTIFIED":        "#9CA3AF",   # neutral grey
    "OUTREACH_SENT":     "#C5DD7E",   # palest green
    "RESPONDED":         "#A8D54A",   # light green
    "QUALIFYING":        "#81B900",   # primary green
    "MEETING_SCHEDULED": "#3B82F6",   # blue (qualified meeting)
    "PROPOSAL_SENT":     "#F59E0B",   # amber (in flight)
    "CLOSED_WON":        "#10B981",   # success green
    "CLOSED_LOST":       "#EF4444",   # red
    "NURTURE":           "#6B7280",   # muted grey
}

# --- Country flags ---------------------------------------------------------

COUNTRY_FLAGS = {
    "SPAIN": "🇪🇸", "PORTUGAL": "🇵🇹", "ITALY": "🇮🇹", "FRANCE": "🇫🇷",
    "GERMANY": "🇩🇪", "AUSTRIA": "🇦🇹", "SWITZERLAND": "🇨🇭",
    "IRELAND": "🇮🇪", "UK": "🇬🇧", "UNITED KINGDOM": "🇬🇧",
    "GREECE": "🇬🇷", "LATVIA": "🇱🇻", "NETHERLANDS": "🇳🇱",
    "BELGIUM": "🇧🇪", "DENMARK": "🇩🇰", "SWEDEN": "🇸🇪",
    "FINLAND": "🇫🇮", "POLAND": "🇵🇱", "SLOVAKIA": "🇸🇰",
    "HUNGARY": "🇭🇺", "CZECHIA": "🇨🇿", "BULGARIA": "🇧🇬",
    "ROMANIA": "🇷🇴", "CROATIA": "🇭🇷", "SLOVENIA": "🇸🇮",
    "ESTONIA": "🇪🇪", "LITHUANIA": "🇱🇹", "TURKEY": "🇹🇷", "TURKIYE": "🇹🇷",
    "BRUSSELS": "🇧🇪",
}


def flag_for(country: str | None) -> str:
    if not country:
        return "🏳️"
    return COUNTRY_FLAGS.get(str(country).strip().upper(), "🏳️")


# --- Badge HTML ------------------------------------------------------------


def tier_badge(tier: int | None, label: str | None = None, size: str = "md") -> str:
    if tier is None:
        return ""
    color = TIER_COLORS.get(int(tier), NEUTRAL)
    pad = "3px 9px" if size == "sm" else "4px 12px"
    fz = "0.72rem" if size == "sm" else "0.82rem"
    txt = f"Tier {tier}" if not label else f"Tier {tier} — {label}"
    return (
        f'<span style="background-color:{color};color:#FFFFFF;padding:{pad};'
        f'border-radius:6px;font-weight:600;font-size:{fz};white-space:nowrap;">'
        f"{txt}</span>"
    )


def stage_badge(stage: str | None, size: str = "md") -> str:
    if not stage:
        return ""
    color = STAGE_COLORS.get(stage, NEUTRAL)
    label = STAGE_LABELS.get(stage, stage)
    pad = "3px 9px" if size == "sm" else "4px 12px"
    fz = "0.72rem" if size == "sm" else "0.82rem"
    return (
        f'<span style="background-color:{color};color:#FFFFFF;padding:{pad};'
        f'border-radius:6px;font-weight:600;font-size:{fz};white-space:nowrap;">'
        f"{label}</span>"
    )


def soft_card(html: str) -> str:
    """Return an HTML card with secondary background. Use with unsafe_allow_html=True."""
    return (
        f'<div style="background:{BG_SECONDARY};border:1px solid {BORDER};'
        f'border-radius:8px;padding:14px;">{html}</div>'
    )


# --- Page-level CSS injected once via st.markdown --------------------------

GLOBAL_CSS = f"""
<style>
  .alfred-card {{
    background: {BG_SECONDARY};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 14px;
    margin-bottom: 8px;
  }}
  .alfred-card-compact {{
    background: {BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 10px 12px;
    margin-bottom: 8px;
  }}
  .alfred-muted {{ color: {TEXT_MUTED}; font-size: 0.85rem; }}
  .alfred-secondary {{ color: {TEXT_SECONDARY}; }}
  .alfred-divider {{
    height: 1px; background: {BORDER}; margin: 12px 0;
  }}
  .stage-pill {{
    display: inline-block;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    color: white;
  }}
  .funnel-row {{
    display: flex; align-items: center; gap: 10px; margin: 6px 0;
  }}
  .funnel-bar {{
    background: {PRIMARY};
    height: 24px;
    border-radius: 4px;
  }}
</style>
"""
