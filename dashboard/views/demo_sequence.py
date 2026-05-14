"""
Page 3 — Automated Sales Sequence (demo storyboard).

5-step Spanish-language storyboard for the May 4 demo. Walks through SUN INT
SDR's end-to-end commercial loop for a real partner contact (CREDA / Filippo
Alfonso Baldaro on the CIRIN project — Horizon Europe Cluster 6). Every step
shows the system's decision logic, the produced output, and what triggers the
next step.

The sequence is a *simulation* — no live LLM calls. Timing is predictable so
the demo never stalls on the network.
"""

from __future__ import annotations

import time

import streamlit as st

from dashboard.styling import (
    BG_SECONDARY, BORDER, PRIMARY, PRIMARY_DARK, PRIMARY_SOFT,
    SUCCESS, INFO, NEUTRAL,
    flag_for, stage_badge, tier_badge,
)


# ---------------------------------------------------------------------------
# Hard-coded scenario (CREDA / Filippo · CIRIN · Spanish)
# ---------------------------------------------------------------------------


SCENARIO = {
    "entity_name": "CREDA — Centre de Recerca en Economia i Desenvolupament Agroalimentari",
    "short_name": "CREDA",
    "country": "Spain",
    "country_code": "ES",
    "language": "ES",
    "contact_name": "Filippo Alfonso Baldaro",
    "contact_first_name": "Filippo",
    "contact_email": "filippo.baldaro@upc.edu",
    "contact_role": "Investigador / Coordinador de proyectos",
    "phone_masked": "+34 XXX XXX XXX",
    "project": "CIRIN",
    "programme": "Horizon Europe — Cluster 6 (Food, Bioeconomy, Natural Resources)",
    "tier": 2,
    "tier_label": "Past Partner",
    "shared_history": (
        "Trabajamos juntos en CIRIN como socios del consorcio. La colaboración fue muy "
        "positiva — Filippo aportó la experiencia económica del lado agro-bioeconómico."
    ),
    "trojan_horse": (
        "Una evaluación de preparación para el cumplimiento específica para los "
        "entregables y plazos de reporting de CIRIN, basada en las áreas donde "
        "consorcios similares de Cluster 6 enfrentaron observaciones en 2024–2025."
    ),
    # ---------- Step 1 — voice ----------
    "voice_script": (
        "Hola Filippo, soy Diego de artica+i. Sé que no esperaba mi llamada — "
        "le robo 30 segundos para ver si tiene sentido hablar.\n\n"
        "Vi que CREDA participa en el proyecto CIRIN dentro de Horizon Europe "
        "Cluster 6. Hemos trabajado con entidades similares en la gestión "
        "administrativa y financiera de este tipo de proyectos.\n\n"
        "Les hemos preparado una evaluación de preparación para el cumplimiento "
        "específica para los entregables y plazos de reporting de CIRIN. Es "
        "específico para su proyecto y completamente gratuito.\n\n"
        "¿Tendría 15 minutos esta semana para repasarlo juntos? Puedo adaptarme a "
        "su horario."
    ),
    "voicemail_script": (
        "Hola Filippo, soy Diego de artica+i. Le llamo porque hemos preparado una "
        "evaluación de cumplimiento específica para el proyecto CIRIN que creo le "
        "será muy útil. Es gratuito y sin compromiso. Le envío un email con los "
        "detalles. Un saludo."
    ),
    # ---------- Step 2 — email ----------
    "email_subject": "Mapa de cumplimiento para CIRIN — específico para tu próximo reporting",
    "email_body": (
        "Hola Filippo,\n\n"
        "Sé que ha pasado tiempo desde CIRIN. Quería compartir algo que creo te "
        "será útil ahora que el consorcio entra en periodo de reporting.\n\n"
        "Después de nuestra colaboración en CIRIN, hemos visto patrones recurrentes "
        "en proyectos de Cluster 6 — especialmente en la fase de justificación "
        "financiera y entregables periódicos. Hemos preparado una evaluación de "
        "preparación para el cumplimiento específica para CIRIN, con las 5 áreas "
        "donde consorcios similares recibieron observaciones de la Comisión en "
        "2024–2025.\n\n"
        "Es una checklist concreta de 1 página, adaptada a la estructura de "
        "vuestro consorcio. Cero coste, cero compromiso — un regalo entre socios.\n\n"
        "¿Tendrías 15 minutos esta semana — jueves o viernes por la mañana — "
        "para repasarlo juntos?\n\n"
        "Un saludo,\n"
        "Diego\n"
        "Gestor de Proyectos Europeos de I+D · artica+i\n"
        "10+ años en gestión de proyectos europeos — desde la firma del GA hasta "
        "entregables finales y auditorías."
    ),
    # ---------- Step 3 — follow-up ----------
    "followup_subject": "Una pregunta concreta sobre el periodic review de CIRIN",
    "followup_body": (
        "Hola Filippo,\n\n"
        "Te escribí hace unos días con la evaluación de cumplimiento para CIRIN. "
        "Sé que estás liado, así que te dejo una sola pregunta.\n\n"
        "En las últimas auditorías de Cluster 6 que hemos visto, los retrasos en "
        "los timesheets de personal y la falta de evidencia de subcontratación "
        "han sido los dos puntos más sancionados. Si quieres, puedo prepararte un "
        "diagnóstico flash de cómo está CIRIN en esos dos frentes — sin coste, "
        "para que lo uses internamente o lo descartes.\n\n"
        "Solo necesito 15 minutos de tu tiempo y la lista de WPs activos. ¿Te "
        "vale martes o miércoles próximo a primera hora?\n\n"
        "Un saludo,\n"
        "Diego\n"
        "Gestor de Proyectos Europeos de I+D · artica+i"
    ),
    "followup_plan": [
        ("Día 0", "Llamada telefónica intentada", "done", "Sin respuesta — buzón de voz"),
        ("Día 0", "Email enviado", "done", "Caballo de Troya entregado"),
        ("Día 3", "Follow-up #1", "current", "Ángulo nuevo: timesheets + subcontratación"),
        ("Día 6", "Solicitud LinkedIn", "planned", "Conexión con nota contextual sobre CIRIN"),
        ("Día 10", "Follow-up final o Nurture", "planned", "Re-engagement a 90 días si no hay respuesta"),
    ],
    # ---------- Step 4 — pipeline update ----------
    "stage_progression": [
        ("IDENTIFIED", "Identificado", "done"),
        ("OUTREACH_SENT", "Outreach enviado", "current"),
        ("RESPONDED", "Respondido", "next"),
        ("QUALIFYING", "Cualificando", "future"),
        ("MEETING_SCHEDULED", "Reunión agendada", "future"),
    ],
    "tracked_actions": [
        ("📞", "Llamada", "Intentada · Sin respuesta · Registrado"),
        ("✉️", "Email #1", "Enviado · Abierto (simulado) · Sin respuesta"),
        ("↩️", "Follow-up #1", "Enviado · Pendiente"),
    ],
    "decision_tree": [
        ("✅", "SI respuesta positiva", "→ mover a QUALIFYING → intentar agendar reunión"),
        ("⚠️", "SI respuesta con objeción", "→ aplicar playbook de objeciones → re-engage"),
        ("❌", "SI respuesta negativa", "→ mover a CLOSED_LOST con motivo"),
        ("⏸️", "SI sin respuesta tras secuencia completa", "→ mover a NURTURE con re-engagement a 90 días"),
    ],
    # ---------- Step 5 — meeting booked ----------
    "incoming_reply": (
        "Gracias por el ofrecimiento de la evaluación. Me interesa verlo. "
        "Tengo disponibilidad el jueves a las 14:00."
    ),
    "alfred_reply": (
        "¡Excelente! Le he enviado una invitación de calendario para el jueves a "
        "las 14:00 CET. Prepararé la evaluación de cumplimiento de CIRIN antes de "
        "nuestra llamada. ¡Esperamos la reunión!"
    ),
    "meeting": {
        "date": "Jueves 8 de mayo de 2026",
        "time": "14:00 — 14:15 CET",
        "attendees": "Filippo Alfonso Baldaro (CREDA) · Diego Moreno (artica+i)",
        "agenda": "Revisión de la evaluación de cumplimiento CIRIN",
        "prep_brief": (
            "Brief pre-reunión auto-generado: resumen de CREDA, contexto del "
            "proyecto CIRIN, rol de Filippo, puntos de conversación recomendados, "
            "y la evaluación de cumplimiento adjunta."
        ),
    },
}

STEP_TITLES = [
    "📞  Paso 1 — Voice Outreach",
    "✉️  Paso 2 — Email Outreach",
    "⏰  Paso 3 — Follow-up Triggered",
    "📊  Paso 4 — Pipeline Stage Update",
    "✅  Paso 5 — Meeting Booked",
]

N_STEPS = len(STEP_TITLES)
AUTO_DELAY_SECONDS = 3.0


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------


def render() -> None:
    st.title("🎬 Secuencia automatizada — Demo en vivo")
    st.caption(
        "SUN INT SDR trabajando un lead Tier 2 (CREDA / Filippo Baldaro · proyecto CIRIN) "
        "desde el primer contacto hasta la reunión agendada."
    )

    _initialise_state()
    _render_session_sidebar()
    _render_controls()
    _render_progress()

    st.markdown("---")

    if not st.session_state.demo_started:
        _render_intro()
        return

    for i in range(st.session_state.demo_step + 1):
        _render_step(i)

    if st.session_state.demo_complete:
        st.markdown("---")
        st.success("✅ Demo completa. Pulsa **Reiniciar** para volver a empezar.")

    if (
        st.session_state.demo_auto
        and st.session_state.demo_running
        and not st.session_state.demo_complete
    ):
        time.sleep(AUTO_DELAY_SECONDS)
        _advance_step()
        st.rerun()


# ---------------------------------------------------------------------------
# State + controls
# ---------------------------------------------------------------------------


def _initialise_state() -> None:
    st.session_state.setdefault("demo_step", -1)
    st.session_state.setdefault("demo_started", False)
    st.session_state.setdefault("demo_running", False)
    st.session_state.setdefault("demo_complete", False)
    st.session_state.setdefault("demo_auto", True)
    st.session_state.setdefault("demo_started_at", None)
    st.session_state.setdefault("demo_llm_calls", 0)
    st.session_state.setdefault("demo_estimated_cost", 0.0)


def _reset() -> None:
    st.session_state.demo_step = -1
    st.session_state.demo_started = False
    st.session_state.demo_running = False
    st.session_state.demo_complete = False
    st.session_state.demo_started_at = None
    st.session_state.demo_llm_calls = 0
    st.session_state.demo_estimated_cost = 0.0


def _start() -> None:
    st.session_state.demo_step = 0
    st.session_state.demo_started = True
    st.session_state.demo_running = True
    st.session_state.demo_complete = False
    st.session_state.demo_started_at = time.time()
    st.session_state.demo_llm_calls = 1
    st.session_state.demo_estimated_cost = 0.002


def _advance_step() -> None:
    if st.session_state.demo_step < 0:
        _start()
        return
    if st.session_state.demo_step + 1 >= N_STEPS:
        st.session_state.demo_complete = True
        st.session_state.demo_running = False
        return
    st.session_state.demo_step += 1
    st.session_state.demo_llm_calls += 2
    st.session_state.demo_estimated_cost += 0.004


def _render_controls() -> None:
    c1, c2, c3, c4 = st.columns([1.4, 1.4, 1.4, 4])
    with c1:
        if st.button(
            "▶ Iniciar Demo",
            type="primary",
            use_container_width=True,
            disabled=st.session_state.demo_started and not st.session_state.demo_complete,
        ):
            _reset()
            _start()
            st.rerun()
    with c2:
        if st.button(
            "⏭ Siguiente Paso",
            use_container_width=True,
            disabled=(not st.session_state.demo_started)
                     or st.session_state.demo_complete
                     or st.session_state.demo_auto,
        ):
            _advance_step()
            st.rerun()
    with c3:
        if st.button("🔄 Reiniciar", use_container_width=True):
            _reset()
            st.rerun()
    with c4:
        st.session_state.demo_auto = st.toggle(
            "Auto-avance (3s)",
            value=st.session_state.demo_auto,
            help="Si lo desactivas, avanza manualmente con el botón 'Siguiente Paso'.",
        )


def _render_progress() -> None:
    if not st.session_state.demo_started:
        return
    current = min(st.session_state.demo_step + 1, N_STEPS)
    progress = current / N_STEPS
    st.progress(progress, text=f"Paso {current} de {N_STEPS}")


def _render_session_sidebar() -> None:
    with st.sidebar:
        st.markdown("---")
        st.markdown("**🎬 Demo session**")
        if not st.session_state.demo_started:
            st.caption("_demo no iniciada_")
            return
        elapsed = time.time() - (st.session_state.demo_started_at or time.time())
        m, s = divmod(int(elapsed), 60)
        st.caption(
            f"Pasos: **{min(st.session_state.demo_step + 1, N_STEPS)}/{N_STEPS}**  \n"
            f"Tiempo: **{m:02d}:{s:02d}**  \n"
            f"LLM calls (sim): **{st.session_state.demo_llm_calls}**  \n"
            f"Coste estimado: **${st.session_state.demo_estimated_cost:.4f}**"
        )


# ---------------------------------------------------------------------------
# Intro + step renderer dispatch
# ---------------------------------------------------------------------------


def _render_intro() -> None:
    s = SCENARIO
    st.markdown("### Escenario de la demo")
    with st.container(border=True):
        st.markdown(
            f"### {flag_for(s['country'])} {s['short_name']} — {s['contact_name']}"
        )
        st.markdown(
            f"**Proyecto:** {s['project']}  ·  {s['programme']}  \n"
            f"**Rol:** {s['contact_role']}  \n"
            f"**Email:** {s['contact_email']}"
        )
        st.markdown(
            tier_badge(s["tier"], s["tier_label"]) + "  " +
            stage_badge("IDENTIFIED"),
            unsafe_allow_html=True,
        )
        st.write("")
        st.markdown(f"**Historial compartido:** {s['shared_history']}")
        st.markdown(f"**Caballo de Troya preparado:** _{s['trojan_horse']}_")
    st.info(
        "Pulsa **▶ Iniciar Demo** para ver a SUN INT SDR ejecutar la secuencia "
        "completa de outreach (5 pasos) en español."
    )


def _render_step(idx: int) -> None:
    s = SCENARIO
    is_current = idx == st.session_state.demo_step and not st.session_state.demo_complete
    state = "running" if is_current and st.session_state.demo_auto else "complete"
    title = STEP_TITLES[idx]
    renderers = [_step_voice, _step_email, _step_followup, _step_pipeline, _step_meeting]

    with st.status(title, expanded=True, state=state) as status:
        renderers[idx](s)
        status.update(label=f"✓ {title}", state="complete")


# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------


def _decision_box(text: str) -> None:
    st.markdown(
        f"<div style='background:{PRIMARY_SOFT};border-left:4px solid {PRIMARY};"
        f"padding:10px 14px;border-radius:6px;margin:8px 0;'>"
        f"<b style='color:{PRIMARY_DARK};'>🧠 Lógica de decisión:</b> "
        f"<span style='color:#1a1a1a;'>{text}</span></div>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Step renderers
# ---------------------------------------------------------------------------


def _step_voice(s: dict) -> None:
    st.markdown(f"### SUN INT SDR llama a {s['contact_name']}")
    cc1, cc2 = st.columns([1, 2])
    with cc1:
        with st.container(border=True):
            st.markdown("**📞 Llamando**")
            st.markdown(
                f"<div style='font-size:1.4rem;color:{PRIMARY};margin:8px 0;'>"
                f"{s['phone_masked']}</div>",
                unsafe_allow_html=True,
            )
            st.markdown(
                "<div style='color:#666;font-style:italic;'>⏱ Llamando...</div>",
                unsafe_allow_html=True,
            )
            st.error("Sin respuesta después de 30 segundos")
    with cc2:
        st.markdown("**🎙 Script de voz (lo que se hubiera dicho)**")
        with st.container(border=True):
            st.markdown(
                f"<div style='white-space:pre-wrap;color:#1a1a1a;line-height:1.5;'>"
                f"{s['voice_script']}</div>",
                unsafe_allow_html=True,
            )
        st.markdown("**📬 Mensaje de buzón de voz dejado**")
        st.info(s["voicemail_script"])

    _decision_box(
        "SUN INT SDR intentó contacto telefónico primero — es el canal de mayor "
        "conversión para contactos Tier 2. Sin respuesta tras 30s → activando "
        "email como canal alternativo según las reglas de la secuencia."
    )


def _step_email(s: dict) -> None:
    st.markdown("### Sin respuesta — SUN INT SDR envía email personalizado")
    with st.container(border=True):
        st.markdown(
            f"<div style='background:{BG_SECONDARY};padding:10px 14px;"
            f"border-radius:6px;margin-bottom:12px;'>"
            f"<b style='color:{PRIMARY_DARK};'>Asunto:</b> "
            f"<span style='color:#1a1a1a;font-weight:600;'>{s['email_subject']}</span></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div style='white-space:pre-wrap;color:#1a1a1a;line-height:1.55;'>"
            f"{s['email_body']}</div>",
            unsafe_allow_html=True,
        )

    word_count = len(s["email_body"].split())
    st.caption(
        f"📤 Enviado por email · 🇪🇸 Español · 📐 Framework 4 fases · "
        f"🎯 Caballo de Troya: evaluación de cumplimiento · "
        f"{word_count} palabras"
    )

    _decision_box(
        "Llamada sin respuesta. Email enviado en las siguientes 2 horas como "
        "canal alternativo. Email personalizado usando el contexto del proyecto "
        "CIRIN y nuestra relación previa como socios del consorcio. Tono "
        "peer-to-peer, no de venta."
    )


def _step_followup(s: dict) -> None:
    st.markdown("### Sin respuesta tras 3 días — SUN INT SDR hace seguimiento")
    st.markdown("**✉️ Follow-up #1** (ángulo distinto al email original)")
    with st.container(border=True):
        st.markdown(
            f"<div style='background:{BG_SECONDARY};padding:10px 14px;"
            f"border-radius:6px;margin-bottom:12px;'>"
            f"<b style='color:{PRIMARY_DARK};'>Asunto:</b> "
            f"<span style='color:#1a1a1a;font-weight:600;'>{s['followup_subject']}</span></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div style='white-space:pre-wrap;color:#1a1a1a;line-height:1.55;'>"
            f"{s['followup_body']}</div>",
            unsafe_allow_html=True,
        )

    st.markdown("**📅 Plan de secuencia**")
    for day, channel, status_key, note in s["followup_plan"]:
        icon, color = {
            "done":    ("✓", SUCCESS),
            "current": ("►", PRIMARY),
            "planned": ("○", NEUTRAL),
        }[status_key]
        bg = PRIMARY_SOFT if status_key == "current" else BG_SECONDARY
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:12px;"
            f"background:{bg};border:1px solid {BORDER};border-radius:6px;"
            f"padding:8px 12px;margin:4px 0;'>"
            f"<span style='font-weight:700;color:{color};font-size:1.2rem;width:24px;'>{icon}</span>"
            f"<span style='font-weight:600;width:60px;color:#1a1a1a;'>{day}</span>"
            f"<span style='color:#1a1a1a;flex:1;'>{channel}</span>"
            f"<span style='color:#666;font-style:italic;'>{note}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    _decision_box(
        "Sin respuesta tras 3 días laborables. Follow-up enviado con un ángulo "
        "alternativo (timesheets + subcontratación, dos puntos sancionados en "
        "auditorías recientes). Próximo punto de contacto: solicitud de conexión "
        "LinkedIn en 3 días si no hay respuesta."
    )


def _step_pipeline(s: dict) -> None:
    st.markdown("### SUN INT SDR actualiza el pipeline")

    st.markdown("**🛤 Progresión de etapa**")
    stage_html: list[str] = []
    for i, (key, label, status_key) in enumerate(s["stage_progression"]):
        if status_key == "done":
            color, text_color = SUCCESS, "#FFFFFF"
        elif status_key == "current":
            color, text_color = PRIMARY, "#FFFFFF"
        elif status_key == "next":
            color, text_color = "#E0E0E0", "#666666"
        else:
            color, text_color = "#F5F5F5", "#999999"
        stage_html.append(
            f"<div style='flex:1;min-width:120px;padding:14px 8px;"
            f"background:{color};color:{text_color};border-radius:8px;"
            f"text-align:center;font-weight:600;font-size:0.85rem;"
            f"border:2px solid {color};'>{label}</div>"
        )
        if i < len(s["stage_progression"]) - 1:
            stage_html.append(
                f"<div style='align-self:center;color:{PRIMARY};"
                f"font-size:1.4rem;font-weight:600;'>→</div>"
            )
    st.markdown(
        f"<div style='display:flex;gap:6px;flex-wrap:wrap;align-items:stretch;'>"
        + "".join(stage_html) + "</div>",
        unsafe_allow_html=True,
    )

    st.write("")
    st.markdown("**📋 Acciones registradas**")
    for icon, label, detail in s["tracked_actions"]:
        with st.container(border=True):
            st.markdown(
                f"<div style='display:flex;align-items:center;gap:12px;'>"
                f"<span style='font-size:1.3rem;'>{icon}</span>"
                f"<b style='color:#1a1a1a;width:100px;'>{label}</b>"
                f"<span style='color:#666;'>{detail}</span></div>",
                unsafe_allow_html=True,
            )

    st.write("")
    st.markdown("**🌳 Árbol de decisión automatizado**")
    for icon, condition, action in s["decision_tree"]:
        st.markdown(
            f"<div style='display:flex;gap:10px;background:{BG_SECONDARY};"
            f"border:1px solid {BORDER};border-radius:6px;padding:8px 12px;margin:4px 0;'>"
            f"<span style='font-size:1.1rem;'>{icon}</span>"
            f"<b style='color:#1a1a1a;'>{condition}</b>"
            f"<span style='color:{PRIMARY_DARK};'>{action}</span></div>",
            unsafe_allow_html=True,
        )

    _decision_box(
        "SUN INT SDR monitoriza continuamente las señales de respuesta en todos los "
        "canales (email opens, LinkedIn replies, llamadas devueltas, calendar "
        "links clicked) y transiciona automáticamente los leads a través del "
        "pipeline según las reglas predefinidas arriba."
    )


def _step_meeting(s: dict) -> None:
    st.markdown(f"### {s['contact_first_name']} responde — SUN INT SDR agenda la reunión")

    st.markdown(f"**💬 Respuesta de {s['contact_first_name']}**")
    with st.container(border=True):
        st.markdown(
            f"<div style='border-left:4px solid {INFO};padding:8px 14px;"
            f"background:{BG_SECONDARY};border-radius:6px;color:#1a1a1a;font-style:italic;'>"
            f"{s['incoming_reply']}</div>",
            unsafe_allow_html=True,
        )

    st.markdown("**🤖 Respuesta automatizada de SUN INT SDR**")
    with st.container(border=True):
        st.markdown(
            f"<div style='border-left:4px solid {PRIMARY};padding:8px 14px;"
            f"background:{PRIMARY_SOFT};border-radius:6px;color:#1a1a1a;'>"
            f"{s['alfred_reply']}</div>",
            unsafe_allow_html=True,
        )

    st.markdown("**📅 Tarjeta de reunión**")
    m = s["meeting"]
    with st.container(border=True):
        st.markdown(
            f"<div style='font-size:1.1rem;font-weight:700;color:{PRIMARY_DARK};margin-bottom:8px;'>"
            f"📅 {m['date']}</div>"
            f"<div style='color:#1a1a1a;margin:4px 0;'><b>Hora:</b> {m['time']}</div>"
            f"<div style='color:#1a1a1a;margin:4px 0;'><b>Asistentes:</b> {m['attendees']}</div>"
            f"<div style='color:#1a1a1a;margin:4px 0;'><b>Agenda:</b> {m['agenda']}</div>",
            unsafe_allow_html=True,
        )
        st.info(f"**📝 Brief pre-reunión:** {m['prep_brief']}")

    st.markdown(
        "<b>📊 Etapa del pipeline:</b> " + stage_badge("MEETING_SCHEDULED") + " ✅",
        unsafe_allow_html=True,
    )

    _decision_box(
        "Respuesta positiva detectada. Horario de reunión extraído automáticamente "
        "del texto. Invitación de calendario enviada. El brief pre-reunión se "
        "generará y enviará automáticamente 24 horas antes de la reunión."
    )
