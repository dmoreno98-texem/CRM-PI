"""
SUN INT SDR — Streamlit dashboard entry point.

Pages live in dashboard/pages/. This file just wires up the sidebar and
routing, plus session-level token-cost reporting.

Run:
  streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

# bootstrap project root so agents/ + skills/ are importable
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from skills import llm_client  # noqa: E402
from dashboard import db  # noqa: E402
from dashboard.styling import GLOBAL_CSS, PRIMARY  # noqa: E402
from dashboard.views import (  # noqa: E402
    architecture,
    crm,
    demo_sequence,
    live_pipeline,
)

PRICE_INPUT_PER_MTOK = 3.0
PRICE_OUTPUT_PER_MTOK = 15.0


def _estimate_cost(in_tok: int, out_tok: int) -> float:
    return in_tok * PRICE_INPUT_PER_MTOK / 1_000_000 + out_tok * PRICE_OUTPUT_PER_MTOK / 1_000_000


PAGES = [
    "🎯 Live Pipeline",
    "📊 Pipeline & CRM",
    "🎬 Demo — Automated Sequence",
    "🏗 System Architecture",
]


def _sidebar() -> str:
    with st.sidebar:
        st.markdown(
            f"<h2 style='color:{PRIMARY};margin:0 0 4px 0;'>🌿 SUN INT SDR</h2>"
            f"<div style='color:#666;font-size:0.85rem;margin-bottom:2px;'>v0.2 Beta</div>"
            f"<div style='color:#666;font-size:0.85rem;margin-bottom:14px;'>Demo Mode — May 4, 2026</div>",
            unsafe_allow_html=True,
        )

        # Honour cross-page navigation requests (e.g. "Open in CRM").
        default_index = 0
        nav_request = st.session_state.pop("nav_page", None)
        if nav_request:
            for i, label in enumerate(PAGES):
                if nav_request.lower() in label.lower():
                    default_index = i
                    break

        page = st.radio(
            "Navigation",
            PAGES,
            index=default_index,
            label_visibility="collapsed",
        )

        st.markdown("---")
        totals = llm_client.session_totals()
        if totals["calls"]:
            cost = _estimate_cost(totals["input_tokens"], totals["output_tokens"])
            st.markdown("**Session usage**")
            st.caption(
                f"{totals['calls']} calls · "
                f"{totals['input_tokens']:,} in / {totals['output_tokens']:,} out\n\n"
                f"Cost: **${cost:.4f}**"
            )
        else:
            st.caption("_no LLM calls this session yet_")

        # CRM totals (persistent across sessions)
        try:
            sc = db.stage_counts()
            total_leads = sum(sc.values())
            if total_leads:
                st.markdown("---")
                st.markdown("**CRM**")
                st.caption(
                    f"{total_leads} leads · "
                    f"{sc.get('IDENTIFIED', 0)} identified · "
                    f"{sc.get('OUTREACH_SENT', 0)} sent · "
                    f"{sc.get('CLOSED_WON', 0)} won"
                )
        except Exception:
            pass

        st.markdown("---")
        st.caption(f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    return page


def main() -> None:
    st.set_page_config(page_title="SUN INT SDR", page_icon="🌿", layout="wide")
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)

    db.init_db()

    page = _sidebar()
    if page.startswith("🎯"):
        live_pipeline.render()
    elif page.startswith("📊"):
        crm.render()
    elif page.startswith("🎬"):
        demo_sequence.render()
    else:
        architecture.render()


main()
