import pytest

from core.agent import ReleaseAgent
from core.config import Settings
from core.demo_app import DEMO_FLAG, is_exposed, score_resume
from core.flagsmith_provider import SimulatedFlagsmith
from core.monitor import TrafficSimulator
from core.risk import ReleaseRequest, assess
from core.store import Store
from core.workflow import ReleaseWorkflow

SETTINGS = Settings(None, None, None, None, "gemini-2.0-flash", ":memory:")


def build(tmp_path):
    store = Store(str(tmp_path / "test.db"))
    provider = SimulatedFlagsmith(store)
    agent = ReleaseAgent(store, SETTINGS)
    workflow = ReleaseWorkflow(store, provider, agent)
    simulator = TrafficSimulator(store, provider)
    return store, provider, agent, workflow, simulator


def demo_request():
    return ReleaseRequest(
        feature_name="AI Resume Scoring",
        flag_key=DEMO_FLAG,
        description="Uses an external LLM to score resumes.",
        owner="Job Portal Team",
        lines_changed=420,
        test_pass_rate=88,
        external_dependency=True,
    )


def test_risk_bands():
    low = assess(ReleaseRequest("Typo fix", "typo", lines_changed=5, test_pass_rate=100))
    assert low.level == "Low"
    critical = assess(ReleaseRequest(
        "Payments AI model migration", "pay", description="uses a model",
        lines_changed=1200, test_pass_rate=60, external_dependency=True,
        touches_payments=True, db_migration=True,
    ))
    assert critical.level == "Critical"
    assert critical.stages[0] == 1 and critical.stages[-1] == 100


def test_bucketing_is_stable_and_proportional():
    users = [f"u{i}" for i in range(4000)]
    exposed = sum(is_exposed(DEMO_FLAG, u, True, 25) for u in users)
    assert 0.20 < exposed / len(users) < 0.30
    assert is_exposed(DEMO_FLAG, "u1", True, 25) == is_exposed(DEMO_FLAG, "u1", True, 25)
    assert not is_exposed(DEMO_FLAG, "u1", False, 100)


def test_rejected_launch_never_touches_flagsmith(tmp_path):
    store, provider, _, workflow, _ = build(tmp_path)
    workflow.propose_release(demo_request())
    approval = workflow.pending_approvals()[0]
    workflow.decide(approval["id"], False, "tester", "not today")
    assert provider.get_flags() == {}
    assert store.q("SELECT status FROM releases")[0]["status"] == "rejected"


def test_full_launch_incident_and_approved_rollback(tmp_path):
    store, provider, agent, workflow, sim = build(tmp_path)
    workflow.propose_release(demo_request())

    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    assert provider.get_flags()[DEMO_FLAG] == {"enabled": True, "rollout": 10}

    sim.tick(8)
    assert not agent.detect_incident().detected

    advance_id = workflow.request_advance(store.q("SELECT id FROM releases")[0]["id"])
    workflow.decide(advance_id, True, "tester")
    assert provider.get_flags()[DEMO_FLAG]["rollout"] == 25

    store.kv_set(f"incident:{DEMO_FLAG}", "1")
    sim.tick(6)
    finding = agent.detect_incident()
    assert finding.detected
    assert finding.suspects[0]["flag_key"] == DEMO_FLAG

    rollback_id = workflow.request_rollback(DEMO_FLAG, finding.headline)
    assert rollback_id is not None
    assert workflow.request_rollback(DEMO_FLAG, finding.headline) is None  # no duplicate proposals

    workflow.decide(rollback_id, True, "tester", "confirmed")
    flag = provider.get_flags()[DEMO_FLAG]
    assert flag == {"enabled": False, "rollout": 0}
    assert store.q("SELECT status FROM releases")[0]["status"] == "rolled_back"


def test_advance_blocked_without_traffic_data(tmp_path):
    _, _, _, workflow, _ = build(tmp_path)
    workflow.propose_release(demo_request())
    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    release_id = workflow.active_releases()[0]["id"]
    with pytest.raises(ValueError):
        workflow.request_advance(release_id)


def test_evidence_pack_contains_audit_and_approvals(tmp_path):
    _, _, _, workflow, _ = build(tmp_path)
    workflow.propose_release(demo_request())
    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    doc = workflow.evidence_markdown(DEMO_FLAG)
    assert "## Approvals" in doc and "## Audit trail" in doc
    assert "approved_launch" in doc


def test_resume_fallback_when_degraded():
    state = {"enabled": True, "rollout": 100}
    ok = score_resume("candidate-1", "python fastapi docker", state, degraded=False)
    bad = score_resume("candidate-1", "python fastapi docker", state, degraded=True)
    assert ok["variant"] == "ai"
    assert bad["variant"] == "fallback"


def test_time_to_mitigate_recorded(tmp_path):
    store, provider, agent, workflow, sim = build(tmp_path)
    workflow.propose_release(demo_request())
    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    sim.tick(8)
    advance = workflow.request_advance(store.q("SELECT id FROM releases")[0]["id"])
    workflow.decide(advance, True, "tester")

    store.kv_set(f"incident:{DEMO_FLAG}", "1")
    sim.tick(6)
    finding = agent.detect_incident()
    workflow.record_incident(finding)
    workflow.record_incident(finding)  # idempotent while open
    assert len(store.q("SELECT id FROM incidents")) == 1

    stats = workflow.mitigation_stats()
    assert stats["mitigated"] == 0

    rollback = workflow.request_rollback(DEMO_FLAG, finding.headline)
    workflow.decide(rollback, True, "tester")
    stats = workflow.mitigation_stats()
    assert stats["mitigated"] == 1
    assert stats["avg_agent_min"] is not None and stats["avg_agent_min"] >= 0
    assert stats["minutes_saved"] is not None


def test_rejected_rollback_keeps_incident_open(tmp_path):
    store, provider, agent, workflow, sim = build(tmp_path)
    workflow.propose_release(demo_request())
    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    sim.tick(8)
    store.kv_set(f"incident:{DEMO_FLAG}", "1")
    sim.tick(6)
    finding = agent.detect_incident()
    workflow.record_incident(finding)
    rollback = workflow.request_rollback(DEMO_FLAG, finding.headline)
    workflow.decide(rollback, False, "tester", "investigating first")
    assert provider.get_flags()[DEMO_FLAG]["enabled"] is True
    assert workflow.mitigation_stats()["mitigated"] == 0


def test_gemini_agent_offline_uses_local_tools(tmp_path):
    from core.gemini_agent import ReleaseGeminiAgent

    store, provider, agent, workflow, sim = build(tmp_path)
    ga = ReleaseGeminiAgent(SETTINGS, store, agent, workflow)
    assert not ga.online
    result = ga.ask("Is anything broken?")
    assert result["answer"].startswith("Health:")
    assert [c["name"] for c in result["tool_calls"]] == ["get_health", "list_releases"]


def test_gemini_propose_rollback_tool_only_queues(tmp_path):
    from core.gemini_agent import ReleaseGeminiAgent

    store, provider, agent, workflow, sim = build(tmp_path)
    workflow.propose_release(demo_request())
    workflow.decide(workflow.pending_approvals()[0]["id"], True, "tester")
    ga = ReleaseGeminiAgent(SETTINGS, store, agent, workflow)
    result = ga._run_tool("propose_rollback", {"flag_key": DEMO_FLAG, "reason": "errors up"})
    assert result["queued"] is True
    # The tool queues an approval; Flagsmith state must be unchanged.
    assert provider.get_flags()[DEMO_FLAG]["enabled"] is True


def test_cli_backend_runs_flagsmith_commands():
    from core.flagsmith_cli import CliFlagsmith

    calls = []

    def fake_runner(args):
        calls.append(args)
        return 0, "ok", ""

    settings = Settings("mgmt-key", "1", "env-key", None, "gemini-2.0-flash", ":memory:", "cli")
    cli = CliFlagsmith(settings, runner=fake_runner)
    assert cli.set_enabled("ai-resume-scoring", True) == "flagsmith flag enable ai-resume-scoring"
    cli.set_rollout("ai-resume-scoring", 25)
    cli.set_enabled("ai-resume-scoring", False)
    assert calls == [
        ["flag", "enable", "ai-resume-scoring"],
        ["flag", "update", "ai-resume-scoring", "--value", "25"],
        ["flag", "disable", "ai-resume-scoring"],
    ]


def test_cli_ensure_flag_creates_feature_once(monkeypatch):
    from core.flagsmith_cli import CliFlagsmith

    calls = []
    settings = Settings("mgmt-key", "1", "env-key", None, "gemini-2.0-flash", ":memory:", "cli")
    cli = CliFlagsmith(settings, runner=lambda args: (calls.append(args) or (0, "", "")))
    monkeypatch.setattr(cli, "get_flags", lambda: {})
    cli.ensure_flag("new-flag", "desc")
    monkeypatch.setattr(cli, "get_flags", lambda: {"new-flag": {"enabled": False, "rollout": 0}})
    cli.ensure_flag("new-flag", "desc")
    assert calls == [["feature", "create", "new-flag", "--value", "0", "--description", "desc"]]


def test_cli_failure_raises_and_keeps_approval_pending(tmp_path):
    from core.flagsmith_cli import CliFlagsmith
    from core.flagsmith_provider import FlagsmithError

    store, _, agent, _, sim = build(tmp_path)
    settings = Settings("mgmt-key", "1", "env-key", None, "gemini-2.0-flash", ":memory:", "cli")
    failing = CliFlagsmith(settings, runner=lambda args: (1, "", "permission denied"))
    workflow = ReleaseWorkflow(store, failing, agent)
    workflow.propose_release(demo_request())
    approval_id = workflow.pending_approvals()[0]["id"]
    with pytest.raises(FlagsmithError):
        workflow.decide(approval_id, True, "tester")
    assert workflow.pending_approvals()[0]["id"] == approval_id
