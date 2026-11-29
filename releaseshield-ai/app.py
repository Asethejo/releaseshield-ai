"""ReleaseShield AI: AI release-safety agent with Flagsmith-powered rollouts and human approval."""
import json
import time

import pandas as pd
import streamlit as st

from core.agent import ReleaseAgent
from core.gemini_agent import ReleaseGeminiAgent
from core.config import load_settings
from core.demo_app import DEMO_FLAG, score_resume
from core.flagsmith_provider import FlagsmithError, make_provider
from core.monitor import TrafficSimulator
from core.risk import ReleaseRequest
from core.store import Store
from core.workflow import ReleaseWorkflow, fmt_time, slugify
from html import escape as _escape

st.set_page_config(page_title="ReleaseShield AI", page_icon="🛡️", layout="wide")

CSS = """
.stApp {
  background:
    radial-gradient(1100px 520px at 8% -8%, rgba(124,92,255,.22), transparent 60%),
    radial-gradient(900px 480px at 105% 0%, rgba(0,194,255,.14), transparent 55%),
    #0B1020;
}
.block-container { padding-top: 1.6rem; max-width: 1280px; }
h1, h2, h3 { letter-spacing: -.01em; }
.hero {
  padding: 28px 32px; border-radius: 22px; margin-bottom: 18px;
  background: linear-gradient(135deg, rgba(124,92,255,.38), rgba(0,194,255,.16));
  border: 1px solid rgba(255,255,255,.10); box-shadow: 0 24px 60px rgba(0,0,0,.35);
}
.hero h1 { margin: 0; font-size: 2.35rem; }
.hero p { margin: .45rem 0 0; opacity: .88; font-size: 1.05rem; max-width: 820px; }
.card {
  background: rgba(19,26,46,.78); border: 1px solid rgba(255,255,255,.08);
  border-radius: 18px; padding: 18px 20px; margin-bottom: 14px;
}
.card.alert { border-color: rgba(239,68,68,.55); background: rgba(70,18,24,.55); }
.kpi-label { font-size: .75rem; text-transform: uppercase; letter-spacing: .08em; opacity: .6; }
.kpi-value { font-size: 1.9rem; font-weight: 700; }
.pill {
  display: inline-block; padding: 3px 11px; border-radius: 999px;
  font-size: .76rem; font-weight: 600; margin-right: 6px; border: 1px solid transparent;
}
.pill-green  { background: rgba(34,197,94,.14);  color: #4ade80; border-color: rgba(74,222,128,.35); }
.pill-amber  { background: rgba(234,179,8,.14);  color: #facc15; border-color: rgba(250,204,21,.35); }
.pill-red    { background: rgba(239,68,68,.14);  color: #f87171; border-color: rgba(248,113,113,.4); }
.pill-blue   { background: rgba(56,189,248,.14); color: #7dd3fc; border-color: rgba(125,211,252,.35); }
.pill-violet { background: rgba(124,92,255,.18); color: #c4b5fd; border-color: rgba(196,181,253,.4); }
.risk-track { height: 14px; border-radius: 999px; background: rgba(255,255,255,.08); overflow: hidden; }
.risk-fill {
  height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, #22c55e, #eab308, #f97316, #ef4444);
}
.timeline { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 6px 0 4px; }
.stage { text-align: center; min-width: 74px; }
.stage .dot {
  width: 56px; height: 56px; border-radius: 50%; margin: 0 auto;
  display: flex; align-items: center; justify-content: center; font-weight: 700;
  background: rgba(255,255,255,.06); border: 2px solid rgba(255,255,255,.14);
}
.stage.done .dot { background: rgba(34,197,94,.18); border-color: #22c55e; color: #4ade80; }
.stage.active .dot {
  background: linear-gradient(135deg, #7C5CFF, #00C2FF); border-color: transparent;
  box-shadow: 0 0 24px rgba(124,92,255,.55); color: white;
}
.stage .lbl { font-size: .72rem; opacity: .6; margin-top: 6px; }
.arrow { opacity: .35; font-size: 1.3rem; }
.flow { display: flex; gap: 10px; flex-wrap: wrap; }
.flow .step {
  flex: 1; min-width: 150px; padding: 14px 16px; border-radius: 16px;
  background: rgba(19,26,46,.78); border: 1px solid rgba(255,255,255,.08);
}
.flow .sn { font-weight: 700; color: #c4b5fd; }
.flow .sd { font-size: .85rem; opacity: .72; margin-top: 4px; }
"""
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

LEVEL_COLOR = {"Low": "green", "Medium": "amber", "High": "red", "Critical": "red"}
KIND_STYLE = {"launch": ("LAUNCH", "blue"), "advance": ("ADVANCE", "violet"), "rollback": ("ROLLBACK", "red")}
SAMPLE_RESUME = (
    "Senior backend engineer. 7 years building Python and FastAPI services on AWS. "
    "Designed SQL data pipelines, containerised with Docker and Kubernetes, owned CI/CD and API reliability."
)
DEMO = {
    "f_name": "AI Resume Scoring",
    "f_key": "ai-resume-scoring",
    "f_desc": "Uses an external LLM to score candidate resumes against job descriptions in the job portal.",
    "f_owner": "Job Portal Team",
    "f_lines": 420,
    "f_tests": 88,
    "f_ext": True,
    "f_pay": False,
    "f_mig": False,
}


def esc(value) -> str:
    return _escape("" if value is None else str(value))


@st.cache_resource
def services():
    settings = load_settings()
    store = Store(settings.db_path)
    provider = make_provider(settings, store)
    agent = ReleaseAgent(store, settings)
    workflow = ReleaseWorkflow(store, provider, agent)
    simulator = TrafficSimulator(store, provider)
    return settings, store, provider, agent, workflow, simulator


settings, store, provider, agent, workflow, simulator = services()

for key, value in DEMO.items():
    st.session_state.setdefault(key, value)
st.session_state.setdefault("approver", "Priya (Developer)")


def load_demo():
    st.session_state.update(DEMO)


def load_flags() -> dict:
    try:
        return provider.get_flags()
    except FlagsmithError as exc:
        st.error(f"Flagsmith unavailable: {exc}")
        return {}


def stage_html(stages: list[int], current) -> str:
    parts = []
    for i, pct in enumerate(stages):
        cls = ""
        if current is not None:
            cls = "done" if i < current else ("active" if i == current else "")
        parts.append(
            f'<div class="stage {cls}"><div class="dot">{pct}%</div><div class="lbl">Stage {i + 1}</div></div>'
        )
    return '<div class="timeline">' + '<span class="arrow">→</span>'.join(parts) + "</div>"


def render_assessment(res: dict) -> None:
    rep = res["report"]
    color = LEVEL_COLOR.get(rep["level"], "amber")
    st.markdown(
        f'<div class="card"><div class="kpi-label">AI risk score</div>'
        f'<div style="display:flex;align-items:baseline;gap:14px;margin-top:4px">'
        f'<div class="kpi-value">{rep["score"]}/100</div>'
        f'<span class="pill pill-{color}">{esc(rep["level"])} risk</span></div>'
        f'<div class="risk-track" style="margin-top:12px"><div class="risk-fill" style="width:{rep["score"]}%"></div></div>'
        f"</div>",
        unsafe_allow_html=True,
    )
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Why this score**")
        if rep["factors"]:
            st.dataframe(
                pd.DataFrame(rep["factors"])[["label", "points", "reason"]],
                hide_index=True,
            )
        else:
            st.success("No major risk factors detected.")
    with right:
        st.markdown("**Required safeguards**")
        for item in rep["safeguards"]:
            st.markdown(f"✓ {esc(item)}")
    st.markdown(
        f'<div class="card"><div class="kpi-label">AI release brief · {esc(res["narrative_source"])}</div>'
        f'<p style="margin:.5rem 0 0;line-height:1.55">{esc(res["narrative"])}</p></div>',
        unsafe_allow_html=True,
    )
    st.markdown("**Proposed rollout.** Every stage needs a human approval and a passing health gate.")
    st.markdown(stage_html(res["stages"], None), unsafe_allow_html=True)
    st.success(f"Launch approval #{res['release_id']} queued. Review it in the Approvals tab.")


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown("## 🛡️ ReleaseShield AI")
    st.text_input("Approver name", key="approver", help="Recorded on every decision in the audit trail.")
    live = provider.mode.startswith("live")
    mode_label = {"live": "Live · API", "live-cli": "Live · CLI"}.get(provider.mode, "Simulated")
    st.markdown(
        f'<span class="pill pill-{"green" if live else "amber"}">● Flagsmith: {mode_label}</span>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Flags are written to your Flagsmith project." if live
        else "No Flagsmith keys set. Flag operations run locally with identical semantics. See README to go live."
    )
    st.caption(
        "AI briefs: Gemini" if settings.gemini_api_key
        else "AI briefs: rule engine (set GEMINI_API_KEY for LLM briefs)"
    )
    st.divider()
    if st.button("🔄 Reset demo data"):
        store.reset()
        st.session_state.pop("last_assessment", None)
        st.rerun()
    st.caption("Reset clears ReleaseShield's local data. It does not delete flags already in your Flagsmith project.")

# ------------------------------------------------------------------ tabs
TABS = st.tabs([
    "🏠 Overview", "🧪 Release Studio", "✅ Approvals", "📡 Live Monitor",
    "🌐 Job Portal", "🧾 Audit & Evidence", "🤖 Ask the Agent", "⏱ Time to Mitigate",
])

# ---------------------------------------------------------------- overview
with TABS[0]:
    st.markdown(
        '<div class="hero"><h1>🛡️ ReleaseShield AI</h1>'
        "<p>An AI release-safety agent. It scores risk, rolls features out gradually through "
        "<b>Flagsmith</b>, detects incidents from live traffic, and never changes production "
        "without a human approving it.</p></div>",
        unsafe_allow_html=True,
    )
    flags = load_flags()
    k = st.columns(5)
    k[0].metric("Releases assessed", store.q("SELECT COUNT(*) AS n FROM releases")[0]["n"])
    k[1].metric("Awaiting approval", len(workflow.pending_approvals()))
    k[2].metric("Flags enabled", sum(v["enabled"] for v in flags.values()))
    k[3].metric(
        "Approved rollbacks",
        store.q("SELECT COUNT(*) AS n FROM approvals WHERE kind='rollback' AND status='approved'")[0]["n"],
    )
    k[4].metric("Audited actions", store.q("SELECT COUNT(*) AS n FROM audit")[0]["n"])

    st.markdown("### How Flagsmith does the real work")
    steps = [
        ("1 · Request", "Developer describes the release"),
        ("2 · AI assess", "Risk score, rollout plan, safeguards"),
        ("3 · Human approves", "Nothing touches production unapproved"),
        ("4 · Flagsmith", "Flag created, enabled, rollout % set via API"),
        ("5 · Monitor", "Live error gates decide each stage"),
        ("6 · Rollback", "Agent proposes, human approves, flag disabled"),
    ]
    st.markdown(
        '<div class="flow">' + "".join(
            f'<div class="step"><div class="sn">{esc(a)}</div><div class="sd">{esc(b)}</div></div>'
            for a, b in steps
        ) + "</div>",
        unsafe_allow_html=True,
    )
    st.markdown("")
    st.info(
        "**Suggested demo:** Release Studio → *Load demo* → run assessment → approve in Approvals → "
        "Live Monitor → simulate traffic → inject a failure → approve the AI-proposed rollback."
    )

# ----------------------------------------------------------- release studio
with TABS[1]:
    st.markdown("## Release Studio")
    st.caption("Describe the change. The AI assesses risk and designs a staged rollout, then queues a launch for human approval.")
    st.button("✨ Load demo: AI resume-scoring release", on_click=load_demo)
    with st.form("release_form"):
        c1, c2 = st.columns([2, 1])
        name = c1.text_input("Feature name", key="f_name")
        flag_key = c2.text_input("Flagsmith flag key", key="f_key")
        desc = st.text_area("What does this change do?", key="f_desc")
        c3, c4, c5 = st.columns(3)
        owner = c3.text_input("Owner team", key="f_owner")
        lines = c4.number_input("Lines changed", min_value=1, max_value=50000, key="f_lines")
        tests = c5.slider("Test pass rate (%)", 0, 100, key="f_tests")
        c6, c7, c8 = st.columns(3)
        ext = c6.checkbox("Calls an external model or service", key="f_ext")
        pay = c7.checkbox("Touches payments or personal data", key="f_pay")
        mig = c8.checkbox("Includes a database migration", key="f_mig")
        submitted = st.form_submit_button("🧠 Run AI safety assessment", type="primary")

    if submitted:
        req = ReleaseRequest(
            feature_name=name.strip(),
            flag_key=slugify(flag_key or name),
            description=desc.strip(),
            owner=owner.strip() or "unknown",
            lines_changed=int(lines),
            test_pass_rate=int(tests),
            external_dependency=ext,
            touches_payments=pay,
            db_migration=mig,
        )
        try:
            st.session_state["last_assessment"] = workflow.propose_release(req)
        except ValueError as exc:
            st.error(str(exc))

    if st.session_state.get("last_assessment"):
        render_assessment(st.session_state["last_assessment"])

# ---------------------------------------------------------------- approvals
with TABS[2]:
    st.markdown("## Approval Queue")
    st.caption("ReleaseShield proposes. A human decides. Every decision is written to the audit trail with the approver's name.")
    pending = workflow.pending_approvals()
    if not pending:
        st.success("Nothing waiting. The agent has no pending changes.")
    for appr in pending:
        label, color = KIND_STYLE[appr["kind"]]
        with st.container(border=True):
            st.markdown(
                f'<span class="pill pill-{color}">{label}</span>'
                f'<b>{esc(appr["flag_key"])}</b> → target <b>{appr["target_percent"]}%</b>',
                unsafe_allow_html=True,
            )
            st.write(appr["reason"])
            st.caption(f"Requested by {appr['requested_by']} · {fmt_time(appr['created_at'])}")
            note = st.text_input("Decision note (optional)", key=f"note_{appr['id']}")
            b1, b2, _ = st.columns([1, 1, 4])
            approve = b1.button("✅ Approve & execute", key=f"ok_{appr['id']}", type="primary")
            reject = b2.button("✖ Reject", key=f"no_{appr['id']}")
            if approve or reject:
                try:
                    message = workflow.decide(appr["id"], approve, st.session_state.approver, note)
                except (FlagsmithError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    st.toast(message)
                    st.rerun()

    st.markdown("### Decision history")
    history = store.q(
        "SELECT kind, flag_key, target_percent, status, requested_by, decided_by, decision_comment, decided_at "
        "FROM approvals WHERE status != 'pending' ORDER BY id DESC LIMIT 50"
    )
    if history:
        for row in history:
            row["decided_at"] = fmt_time(row["decided_at"]) if row["decided_at"] else ""
        st.dataframe(pd.DataFrame(history), hide_index=True)
    else:
        st.caption("No decisions yet.")

# ------------------------------------------------------------------ monitor
with TABS[3]:
    st.markdown("## Live Monitor")
    st.caption(
        "Simulated production traffic, exposed to each flag by stable user bucketing. "
        "Errors are attributed to the flag that caused them, which powers the incident detective."
    )
    flags = load_flags()
    enabled = [k for k, v in flags.items() if v["enabled"]]

    b = st.columns([1.2, 2, 1, 1])
    if b[0].button("▶ Simulate 5 min of traffic", type="primary"):
        simulator.tick(5)
    if enabled:
        target = b[1].selectbox("Inject a failure into", enabled, key="inject_target")
        if b[2].button("💥 Inject failure"):
            store.kv_set(f"incident:{target}", "1")
            st.toast(f"Failure injected into {target}")
    else:
        b[1].info("Enable a release to inject failures.")
    if b[3].button("🧹 Clear failures"):
        for k in flags:
            store.kv_set(f"incident:{k}", "0")

    finding = agent.detect_incident()
    workflow.record_incident(finding)
    m = st.columns(4)
    m[0].metric(
        "Error rate (recent)",
        f"{finding.current_error_rate:.2%}",
        delta=f"baseline {finding.baseline_error_rate:.2%}",
        delta_color="inverse",
    )
    m[1].metric("p95 latency", f"{finding.p95_ms:.0f} ms")
    m[2].metric("Samples", finding.samples)
    m[3].metric("Flags enabled", len(enabled))

    if finding.detected:
        st.error(f"🚨 {finding.headline}")
        if finding.suspects:
            top = finding.suspects[0]
            st.markdown(
                f"**🕵️ AI incident detective:** the most likely cause is **`{top['flag_key']}`**. "
                f"{top['reason']}."
            )
            if st.button("🤖 Ask agent to propose a rollback", type="primary"):
                reason = f"{finding.headline}. Suspect `{top['flag_key']}`: {top['reason']}."
                if workflow.request_rollback(top["flag_key"], reason):
                    st.rerun()
                st.info("A rollback for this flag is already awaiting approval.")
    else:
        st.caption(finding.headline)

    rows = store.recent_metrics(90)
    if rows:
        df = pd.DataFrame(rows)
        df["error_rate_pct"] = (df["errors"] / df["requests"] * 100).round(3)
        c1, c2 = st.columns(2)
        c1.markdown("**Error rate (%)**")
        c1.line_chart(df[["error_rate_pct"]])
        c2.markdown("**p95 latency (ms)**")
        c2.line_chart(df[["p95_ms"]])

    st.markdown("### Active rollouts")
    active = workflow.active_releases()
    if not active:
        st.caption("No rollouts in progress. Approve a launch to start one.")
    for rel in active:
        stages = json.loads(rel["stages_json"])
        with st.container(border=True):
            st.markdown(
                f"**{esc(rel['feature_name'])}** · flag `{esc(rel['flag_key'])}` · "
                f"currently **{rel['rollout_percent']}%**"
            )
            st.markdown(stage_html(stages, rel["stage_index"]), unsafe_allow_html=True)
            nxt = rel["stage_index"] + 1
            if nxt < len(stages):
                if st.button(f"Request advance to {stages[nxt]}%", key=f"adv_{rel['id']}"):
                    try:
                        workflow.request_advance(rel["id"])
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.rerun()

    st.markdown("### Flag states in Flagsmith")
    if flags:
        table = pd.DataFrame(
            [{"flag": k, "enabled": v["enabled"], "rollout": v["rollout"]} for k, v in flags.items()]
        )
        st.dataframe(
            table,
            hide_index=True,
            column_config={
                "rollout": st.column_config.ProgressColumn("Rollout", min_value=0, max_value=100, format="%d%%"),
            },
        )
    else:
        st.caption("No flags yet.")

# -------------------------------------------------------------- job portal
with TABS[4]:
    st.markdown("## Job Portal: the application being protected")
    st.caption(
        "The app asks Flagsmith for its flag state on every request. Candidates are bucketed by a stable hash, "
        "so a 25% rollout means the same 25% of candidates every time."
    )
    flags = load_flags()
    state = flags.get(DEMO_FLAG, {"enabled": False, "rollout": 0})
    degraded = store.kv_get(f"incident:{DEMO_FLAG}") == "1"
    s = st.columns(3)
    s[0].metric("AI resume scoring", "ON" if state["enabled"] else "OFF")
    s[1].metric("Rollout", f"{state['rollout']}%")
    s[2].metric("AI scorer health", "Degraded" if degraded else "Healthy")

    uid = st.text_input("Candidate ID", value="candidate-42")
    resume = st.text_area("Resume", value=SAMPLE_RESUME, height=130)
    if st.button("Score resume"):
        out = score_resume(uid, resume, state, degraded)
        pill = {"ai": "violet", "fallback": "amber", "control": "blue"}[out["variant"]]
        st.markdown(
            f'<div class="card"><span class="pill pill-{pill}">{out["variant"].upper()}</span>'
            f'<b>Score {out["score"]}/100</b>'
            f'<div style="opacity:.75;margin-top:6px">{esc(out["message"])}</div></div>',
            unsafe_allow_html=True,
        )

    sample = [score_resume(f"sample-{i}", "", state, degraded)["variant"] for i in range(300)]
    counts = pd.Series(sample).value_counts().reindex(["ai", "fallback", "control"], fill_value=0)
    st.markdown("**Who gets which experience (300 simulated candidates)**")
    st.bar_chart(counts)

# ---------------------------------------------------------- audit & evidence
with TABS[5]:
    st.markdown("## Audit Trail & Release Evidence")
    rows = store.audit_rows()
    if rows:
        df = pd.DataFrame(rows)
        df["time"] = df["ts"].apply(fmt_time)
        df = df[["time", "actor", "action", "flag_key", "detail", "flagsmith_call"]]
        st.dataframe(df, hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button(
            "⬇ Download audit (CSV)", df.to_csv(index=False).encode(), "releaseshield_audit.csv", "text/csv",
        )
        c2.download_button(
            "⬇ Download audit (JSON)", json.dumps(rows, indent=2), "releaseshield_audit.json", "application/json",
        )
    else:
        st.info("The audit trail is empty. Every assessment, approval and Flagsmith call appears here.")

    st.markdown("### Release evidence pack")
    releases = store.q("SELECT flag_key, feature_name FROM releases ORDER BY id DESC")
    if releases:
        names = {r["flag_key"]: r["feature_name"] for r in releases}
        choice = st.selectbox("Release", list(names), format_func=lambda k: names[k])
        st.download_button(
            "⬇ Download evidence pack (Markdown)",
            workflow.evidence_markdown(choice),
            f"{choice}-evidence.md",
            "text/markdown",
        )
    else:
        st.caption("Evidence packs appear once a release has been assessed.")

# ================================================================ Ask the Agent
@st.cache_resource
def gemini_agent():
    return ReleaseGeminiAgent(settings, store, agent, workflow)


with TABS[6]:
    st.markdown("## Ask the Agent")
    st.caption(
        "Gemini reasons over live release data through Python tools and can propose a rollback. "
        "It cannot change Flagsmith: every action waits for a human."
    )
    ga = gemini_agent()
    if ga.online:
        st.markdown('<span class="pill pill-green">● Gemini connected (function calling)</span>', unsafe_allow_html=True)
    else:
        st.markdown('<span class="pill pill-amber">● Offline: local tools only. Add GEMINI_API_KEY for Gemini reasoning.</span>', unsafe_allow_html=True)

    if "chat" not in st.session_state:
        st.session_state.chat = []

    examples = [
        "Is anything broken right now?",
        "Which release is rolling out, and at what percent?",
        "Should we roll back? Explain why.",
    ]
    ex_cols = st.columns(3)
    for i, example in enumerate(examples):
        if ex_cols[i].button(example, key=f"ex_{i}", use_container_width=True):
            st.session_state["pending_q"] = example

    with st.form("ask_form", clear_on_submit=True):
        typed = st.text_input("Your question", placeholder="Ask about releases, health or rollbacks…")
        asked = st.form_submit_button("Ask", type="primary")

    question = st.session_state.pop("pending_q", None) or (typed.strip() if asked and typed.strip() else None)
    if question:
        with st.spinner("Agent is checking live data…"):
            result = ga.ask(question)
        st.session_state.chat.append({"q": question, **result})

    for turn in reversed(st.session_state.chat[-10:]):
        with st.chat_message("user"):
            st.write(turn["q"])
        with st.chat_message("assistant"):
            st.write(turn["answer"])
            if turn.get("note"):
                st.caption(turn["note"])
            with st.expander(f"Tool calls ({len(turn['tool_calls'])}) · {turn['source']}"):
                for call in turn["tool_calls"]:
                    st.json(call)


# ================================================================ Time to mitigate
with TABS[7]:
    st.markdown("## Time to Mitigate")
    st.caption(
        "Measured from the moment the incident detective flags a problem to the moment a human-approved "
        "rollback executes in Flagsmith. It includes human approval time."
    )
    stats = workflow.mitigation_stats()
    k = st.columns(4)
    k[0].metric("Incidents", len(stats["incidents"]))
    k[1].metric("Mitigated", stats["mitigated"])
    k[2].metric(
        "Avg time to mitigate",
        f"{stats['avg_agent_min']:.2f} min" if stats["avg_agent_min"] is not None else "—",
    )
    k[3].metric("Manual baseline (assumed)", f"{stats['manual_baseline_min']:.0f} min")

    if stats["minutes_saved"] is not None:
        if stats["minutes_saved"] >= 0:
            st.success(
                f"Average saving: {stats['minutes_saved']:.1f} minutes per incident against the manual baseline."
            )
        else:
            st.warning("Mitigation is slower than the manual baseline for these incidents.")
    if stats["avg_approval_wait_min"] is not None:
        st.caption(f"Average time waiting for human approval: {stats['avg_approval_wait_min']:.2f} min.")

    if stats["incidents"]:
        rows = []
        for r in stats["incidents"]:
            rows.append({
                "flag": r["flag_key"],
                "status": r["status"],
                "detected": fmt_time(r["detected_at"]),
                "minutes_to_mitigate": (
                    round((r["mitigated_at"] - r["detected_at"]) / 60, 2) if r["mitigated_at"] else None
                ),
                "detail": r["suspect_reason"],
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.info("No incidents yet. Inject a failure in Live Monitor to create one.")

    st.markdown(
        "**Making the baseline credible:** the 30-minute manual baseline is an assumption. "
        "Replace it with your team's median rollback time by setting `RELEASESHIELD_MANUAL_MINUTES`."
    )
