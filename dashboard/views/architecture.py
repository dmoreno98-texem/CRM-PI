"""
Page 4 — System Architecture (explainer for non-technical viewers).

Four sections:
  1. Current System — what we built (pipeline + agent cards).
  2. CRM Vision — hybrid AI/CRM architecture + functional coverage matrix.
  3. Agents vs. Chat comparison.
  4. Impact & Scale metrics.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.styling import (
    BG, BG_SECONDARY, BORDER,
    PRIMARY, PRIMARY_DARK, PRIMARY_SOFT,
    INFO, NEUTRAL,
    TEXT, TEXT_SECONDARY, TEXT_MUTED,
)


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------


def render() -> None:
    st.title("🏗  System Architecture")
    st.caption("From cold partner list to send-ready outreach — and the road to a full CRM.")

    _section_current_system()
    st.markdown("---")
    _section_crm_vision()
    st.markdown("---")
    _section_agents_vs_chat()
    st.markdown("---")
    _section_impact_metrics()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _box(emoji: str, name: str, sub: str, bg: str = None) -> str:
    bg = bg or BG_SECONDARY
    return (
        f"<div style='flex:1;min-width:120px;padding:14px;background:{bg};"
        f"border-radius:8px;text-align:center;border:1px solid {BORDER};'>"
        f"<div style='font-size:1.5rem;'>{emoji}</div>"
        f"<b style='color:{TEXT};'>{name}</b><br/>"
        f"<small style='color:#666;'>{sub}</small></div>"
    )


def _arrow() -> str:
    return f"<div style='align-self:center;color:{PRIMARY};font-size:1.4rem;font-weight:600;'>→</div>"


def _bidirectional_arrow() -> str:
    return f"<div style='align-self:center;color:{PRIMARY};font-size:1.6rem;font-weight:600;'>⇅</div>"


# ---------------------------------------------------------------------------
# Section 1 — Current System
# ---------------------------------------------------------------------------


def _section_current_system() -> None:
    st.markdown("## 1. Sistema actual — lo que ya construimos")
    st.markdown("### Pipeline flow")
    pieces = [
        _box("🔍", "Search", "Entity / sector lookup"),
        _arrow(),
        _box("🛰", "Scout", "Market intel"),
        _arrow(),
        _box("🏹", "Hunter", "Apollo lookup"),
        _arrow(),
        _box("📊", "Classifier", "Tier 1–4"),
        _arrow(),
        _box("💎", "Trojan Horse", "8 inputs"),
        _arrow(),
        _box("✉️", "Messenger", "4-phase email"),
        _arrow(),
        _box("📤", "CRM", "Pipeline state"),
        _arrow(),
        _box("⏰", "Follow-up", "Cadence engine"),
    ]
    st.markdown(
        f"<div style='display:flex;align-items:stretch;gap:6px;flex-wrap:wrap;'>"
        + "".join(pieces)
        + "</div>",
        unsafe_allow_html=True,
    )

    st.write("")
    st.markdown("### Agentes y sus capacidades actuales")

    agents_info = [
        ("🛰 Scout", "Market intelligence",
         "Investiga el historial de proyectos UE de una entidad, su rol y "
         "eventos disparadores. También descubre entidades candidatas por tipo, "
         "país o sector mediante el LLM y CORDIS.",
         "Claude Sonnet 4.5 · CORDIS API + web search."),
        ("🏹 Hunter", "Contact enrichment",
         "Encuentra contactos decisores en entidades donde sólo conocemos la "
         "organización. Filtra por roles relevantes (PI, Project Coordinator, "
         "Grants Manager...).",
         "Apollo.io API (people search, enrichment, organization lookup)."),
        ("📊 Classifier", "Relationship tiering",
         "Reglas deterministas → Tier 1 (Activo) / 2 (Pasado) / 3 (Conocido) / "
         "4 (Frío). Calcula un priority score 1–10.",
         "Pure Python — no LLM cost, instantáneo."),
        ("💎 Trojan Horse", "Value proposition",
         "Genera 8 inputs estratégicos por contacto: pain point, deliverable, "
         "social proof, CTA. Adaptado a tipo de entidad y fase del proyecto.",
         "Claude Sonnet 4.5, batched (3 contactos por llamada)."),
        ("✉️ Messenger", "Email drafting",
         "Redacta emails de 150–200 palabras siguiendo el framework de 4 fases "
         "en el idioma del contacto (ES para España, EN para el resto). Valida "
         "estructura post-hoc.",
         "Claude Sonnet 4.5, batched (3 contactos por llamada)."),
        ("🎬 SUN INT SDR (orchestrator)", "Routing + persistencia",
         "Orquesta el pipeline, persiste contactos en SQLite, gestiona "
         "transiciones de etapa, programa follow-ups, regenera ofertas y "
         "emails de seguimiento bajo demanda.",
         "Pure Python · SQLite · Streamlit dashboard."),
    ]
    cols = st.columns(3)
    for i, (name, role, desc, tools) in enumerate(agents_info):
        with cols[i % 3]:
            with st.container(border=True):
                st.markdown(f"### {name}")
                st.markdown(f"**{role}**")
                st.write(desc)
                st.caption(f"🔧 {tools}")


# ---------------------------------------------------------------------------
# Section 2 — CRM Vision
# ---------------------------------------------------------------------------


def _section_crm_vision() -> None:
    st.markdown("## 2. Arquitectura CRM Escalable — Enfoque Híbrido")
    st.caption(
        "Visión de la siguiente fase: SUN INT SDR (capa de inteligencia) integrado "
        "con un CRM de operaciones comerciales mediante sincronización bidireccional."
    )

    # --- Diagram with two layers + bidirectional sync ---
    alfred_layer = (
        f"<div style='flex:1;min-width:260px;padding:18px;background:{PRIMARY_SOFT};"
        f"border:2px solid {PRIMARY};border-radius:10px;'>"
        f"<div style='font-size:1.1rem;font-weight:700;color:{PRIMARY_DARK};margin-bottom:10px;'>"
        f"🌿 SUN INT SDR Layer (AI Intelligence)</div>"
        f"<div style='color:#1a1a1a;font-size:0.92rem;line-height:1.7;'>"
        f"• Prospecting & discovery<br/>"
        f"• Contact enrichment<br/>"
        f"• Tier classification<br/>"
        f"• Personalized email drafting<br/>"
        f"• Automated outreach (call + email)<br/>"
        f"• Follow-up sequences<br/>"
        f"• Pipeline intelligence & scoring</div>"
        f"</div>"
    )
    crm_layer = (
        f"<div style='flex:1;min-width:260px;padding:18px;background:{BG_SECONDARY};"
        f"border:2px solid {INFO};border-radius:10px;'>"
        f"<div style='font-size:1.1rem;font-weight:700;color:{INFO};margin-bottom:10px;'>"
        f"🏢 CRM Platform Layer (Business Ops)</div>"
        f"<div style='color:#1a1a1a;font-size:0.92rem;line-height:1.7;'>"
        f"• Account & contact management<br/>"
        f"• Opportunity tracking<br/>"
        f"• Proposals & contracts<br/>"
        f"• Revenue forecasting<br/>"
        f"• Team collaboration<br/>"
        f"• GDPR & access control<br/>"
        f"• Reporting dashboards</div>"
        f"</div>"
    )
    sync_label = (
        f"<div style='align-self:center;text-align:center;min-width:120px;'>"
        f"<div style='color:{PRIMARY};font-size:2rem;font-weight:700;'>⇅</div>"
        f"<div style='color:{PRIMARY_DARK};font-size:0.85rem;font-weight:600;'>API sync<br/>bidireccional</div>"
        f"</div>"
    )
    st.markdown(
        f"<div style='display:flex;gap:12px;align-items:stretch;flex-wrap:wrap;'>"
        f"{alfred_layer}{sync_label}{crm_layer}"
        f"</div>",
        unsafe_allow_html=True,
    )

    st.write("")
    st.markdown("### Matriz de cobertura funcional")

    rows = [
        ("Contact discovery & enrichment",        "✅ Primary",       "Stores results",       "Built"),
        ("Lead scoring & classification",         "✅ Primary",       "Inherits scores",      "Built"),
        ("Personalized outreach",                 "✅ Primary",       "Tracks sends",         "Built"),
        ("Automated follow-up sequences",         "✅ Primary",       "Logs activity",        "Built"),
        ("Pipeline stage tracking",               "✅ Current",       "✅ Phase 2",           "Built"),
        ("Voice outreach",                        "✅ Scripts ready", "Logs calls",           "Demo"),
        ("Opportunity management",                "Feeds data",       "✅ Primary",           "Phase 2"),
        ("Proposal & contract management",        "Generates drafts", "✅ Primary",           "Phase 2"),
        ("Revenue forecasting",                   "Provides pipeline","✅ Primary",           "Phase 2"),
        ("Marketing automation",                  "✅ Campaigns",     "✅ Tracking",          "Phase 2"),
        ("Reporting & KPIs",                      "✅ AI analytics",  "✅ Dashboards",        "Phase 2"),
        ("GDPR & access control",                 "Flags PII",        "✅ Primary",           "Phase 2"),
    ]

    status_color = {
        "Built":   PRIMARY,        # green
        "Demo":    INFO,           # blue
        "Phase 2": "#999999",      # grey
    }

    # Header
    header = (
        f"<div style='display:grid;grid-template-columns:2.4fr 1.4fr 1.4fr 0.9fr;"
        f"gap:1px;background:{BORDER};border:1px solid {BORDER};border-radius:8px;"
        f"overflow:hidden;font-size:0.88rem;'>"
        f"<div style='background:{BG_SECONDARY};padding:10px 12px;font-weight:700;color:#1a1a1a;'>Function</div>"
        f"<div style='background:{BG_SECONDARY};padding:10px 12px;font-weight:700;color:#1a1a1a;'>SUN INT SDR (AI Layer)</div>"
        f"<div style='background:{BG_SECONDARY};padding:10px 12px;font-weight:700;color:#1a1a1a;'>CRM Platform</div>"
        f"<div style='background:{BG_SECONDARY};padding:10px 12px;font-weight:700;color:#1a1a1a;text-align:center;'>Status</div>"
    )
    body = ""
    for func, alfred_role, crm_role, status in rows:
        color = status_color[status]
        body += (
            f"<div style='background:{BG};padding:10px 12px;color:#1a1a1a;'>{func}</div>"
            f"<div style='background:{BG};padding:10px 12px;color:#1a1a1a;'>{alfred_role}</div>"
            f"<div style='background:{BG};padding:10px 12px;color:#1a1a1a;'>{crm_role}</div>"
            f"<div style='background:{BG};padding:10px 12px;text-align:center;'>"
            f"<span style='background:{color};color:#FFFFFF;padding:3px 10px;"
            f"border-radius:6px;font-weight:600;font-size:0.78rem;'>{status}</span></div>"
        )
    st.markdown(header + body + "</div>", unsafe_allow_html=True)

    st.caption(
        f"Leyenda: "
        f"<span style='background:{PRIMARY};color:#FFFFFF;padding:2px 8px;border-radius:5px;font-weight:600;'>Built</span>  "
        f"<span style='background:{INFO};color:#FFFFFF;padding:2px 8px;border-radius:5px;font-weight:600;'>Demo</span>  "
        f"<span style='background:#999999;color:#FFFFFF;padding:2px 8px;border-radius:5px;font-weight:600;'>Phase 2</span>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Section 3 — Agents vs. Chat
# ---------------------------------------------------------------------------


def _section_agents_vs_chat() -> None:
    st.markdown("## 3. Agentes multi-task vs. asistente de chat")
    df = pd.DataFrame(
        {
            "Capability": [
                "Find prospects",
                "Find contacts (with verified email)",
                "Write outreach emails",
                "Persistent memory",
                "External tools / APIs",
                "Autonomy",
                "Throughput",
            ],
            "Copilot / ChatGPT": [
                "❌ user must paste",
                "❌ none",
                "✅ one at a time",
                "❌ session only",
                "🟡 limited",
                "❌ reactive",
                "1 at a time",
            ],
            "SUN INT SDR (multi-agent)": [
                "✅ via CORDIS / Apollo / sector search",
                "✅ Apollo people search + enrichment",
                "✅ batched, per-contact, ES/EN",
                "✅ SQLite CRM with full interaction log",
                "✅ Apollo, CORDIS, F&T Portal",
                "✅ proactive (cron + triggers)",
                "200+ contacts / day",
            ],
        }
    )
    st.dataframe(df, hide_index=True, use_container_width=True)


# ---------------------------------------------------------------------------
# Section 4 — Impact & Scale Metrics
# ---------------------------------------------------------------------------


def _section_impact_metrics() -> None:
    st.markdown("## 4. Impacto y escala")

    cards = [
        ("⚡ Tiempo por contacto",   "30 segundos",    "vs. 45 min manual",       "90× más rápido"),
        ("📈 Capacidad diaria",      "200+ contactos", "vs. 10–15 (SDR humano)", "13–20× volumen"),
        ("💰 Coste por contacto",    "€0.003",         "vs. €15–25 (tiempo humano)", "≈ 5,000× menor"),
        ("🌍 Idiomas",               "2 (ES / EN)",    "escalable a 6+",          "expansión planificada"),
        ("🕒 Horas operativas",      "24 / 7",         "vs. 8h / día",            "3× cobertura"),
        ("💼 Coste anual",           "≈ €2,000",       "vs. €25k–35k (junior SDR)", "10–17× ahorro"),
    ]

    cols = st.columns(3)
    for i, (label, big, sub, delta) in enumerate(cards):
        with cols[i % 3]:
            st.markdown(
                f"<div style='background:{BG_SECONDARY};border:1px solid {BORDER};"
                f"border-radius:10px;padding:18px;margin-bottom:12px;height:155px;'>"
                f"<div style='color:{TEXT_SECONDARY};font-size:0.85rem;font-weight:600;margin-bottom:6px;'>{label}</div>"
                f"<div style='color:{PRIMARY_DARK};font-size:1.7rem;font-weight:700;line-height:1.1;'>{big}</div>"
                f"<div style='color:{TEXT_SECONDARY};font-size:0.82rem;margin-top:6px;'>{sub}</div>"
                f"<div style='color:{PRIMARY};font-size:0.82rem;font-weight:600;margin-top:4px;'>↑ {delta}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

    st.caption(
        "Coste por contacto incluye llamadas LLM (Claude Sonnet 4.5) y enriquecimiento "
        "Apollo. El coste anual de SUN INT SDR suma infraestructura, APIs y mantenimiento."
    )
