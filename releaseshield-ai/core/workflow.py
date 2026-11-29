"""Release lifecycle: propose -> human approves launch -> health-gated advances -> approved rollback.

Flagsmith is only ever changed inside decide(), i.e. after a human has approved.
Incidents are tracked from detection to mitigation so time-to-mitigate can be measured.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from dataclasses import asdict

from .flagsmith_provider import FlagsmithError
from .logging_setup import get_logger
from .risk import ReleaseRequest, assess

AGENT = "ReleaseShield Agent"
MANUAL_BASELINE_MIN = float(os.environ.get("RELEASESHIELD_MANUAL_MINUTES", "30"))
log = get_logger()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", (text or "").strip().lower()).strip("-")


def fmt_time(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


class ReleaseWorkflow:
    def __init__(self, store, provider, agent):
        self.store = store
        self.provider = provider
        self.agent = agent

    # ------------------------------------------------------------- queries
    def pending_approvals(self) -> list[dict]:
        return self.store.q("SELECT * FROM approvals WHERE status='pending' ORDER BY id DESC")

    def active_releases(self) -> list[dict]:
        return self.store.q("SELECT * FROM releases WHERE status='rolling' ORDER BY id DESC")

    def release_by_flag(self, flag_key: str) -> dict | None:
        rows = self.store.q("SELECT * FROM releases WHERE flag_key=?", (flag_key,))
        return rows[0] if rows else None

    def _pending(self, flag_key: str, kind: str) -> list[dict]:
        return self.store.q(
            "SELECT id FROM approvals WHERE flag_key=? AND kind=? AND status='pending'",
            (flag_key, kind),
        )

    def _new_approval(self, release_id, flag_key, kind, target, reason, requested_by) -> int:
        return self.store.x(
            """INSERT INTO approvals (release_id, flag_key, kind, target_percent, status, reason, requested_by, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (release_id, flag_key, kind, target, "pending", reason, requested_by, time.time()),
        )

    # ------------------------------------------------- agent proposes (no side effects)
    def propose_release(self, req: ReleaseRequest) -> dict:
        if not req.flag_key:
            raise ValueError("A Flagsmith flag key is required.")
        if self.release_by_flag(req.flag_key):
            raise ValueError(f"A release already uses the flag '{req.flag_key}'. Choose another key.")

        report = assess(req)
        narrative, source = self.agent.narrate_risk(req, report)
        now = time.time()
        rid = self.store.x(
            """INSERT INTO releases (feature_name, flag_key, description, owner, risk_score, risk_level,
               report_json, stages_json, narrative, status, stage_index, rollout_percent, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (req.feature_name, req.flag_key, req.description, req.owner, report.score, report.level,
             json.dumps(asdict(report)), json.dumps(report.stages), narrative, "proposed", -1, 0, now, now),
        )
        self._new_approval(
            rid, req.flag_key, "launch", report.stages[0],
            f"Launch '{req.feature_name}' to {report.stages[0]}% of users. Risk {report.score}/100 ({report.level}).",
            AGENT,
        )
        self.store.audit(AGENT, "risk_assessed", req.flag_key,
                         f"{report.level} risk, {report.score}/100; plan {report.stages}")
        self.store.audit(AGENT, "approval_requested", req.flag_key, "Launch awaiting human approval")
        log.info("Release %s assessed: %s risk (%d/100), plan %s", req.flag_key, report.level, report.score, report.stages)
        return {
            "release_id": rid,
            "report": asdict(report),
            "narrative": narrative,
            "narrative_source": source,
            "stages": report.stages,
        }

    def request_advance(self, release_id: int) -> int:
        rel = self.store.q("SELECT * FROM releases WHERE id=?", (release_id,))[0]
        if rel["status"] != "rolling":
            raise ValueError("This release is not rolling out.")
        if self._pending(rel["flag_key"], "advance"):
            raise ValueError("The next stage is already awaiting approval.")
        stages = json.loads(rel["stages_json"])
        nxt = rel["stage_index"] + 1
        if nxt >= len(stages):
            raise ValueError("Already at full rollout.")

        finding = self.agent.detect_incident()
        if finding.samples < 5:
            raise ValueError("Not enough live traffic yet. Run the monitor for a few ticks first.")
        if finding.detected:
            raise ValueError(f"Health gate blocked: {finding.headline}. Resolve the incident or roll back first.")

        target = stages[nxt]
        aid = self._new_approval(
            rel["id"], rel["flag_key"], "advance", target,
            f"Health gate passed (error rate {finding.current_error_rate:.2%}, p95 {finding.p95_ms:.0f} ms). "
            f"Advance from {rel['rollout_percent']}% to {target}%.",
            AGENT,
        )
        self.store.audit(AGENT, "approval_requested", rel["flag_key"], f"Advance to {target}%")
        log.info("Advance requested for %s to %d%% (approval %d)", rel["flag_key"], target, aid)
        return aid

    # ------------------------------------------------------- incidents
    def record_incident(self, finding) -> int | None:
        """Open an incident the first time the detective flags a suspect. Idempotent while it is open."""
        if not finding.detected or not finding.suspects:
            return None
        top = finding.suspects[0]
        # The detective looks back over recent ticks, so a flag already rolled back can still appear.
        if not self.provider.get_flags().get(top["flag_key"], {}).get("enabled"):
            return None
        open_rows = self.store.q(
            "SELECT id FROM incidents WHERE flag_key=? AND status!='mitigated' ORDER BY id DESC",
            (top["flag_key"],),
        )
        if open_rows:
            return open_rows[0]["id"]
        iid = self.store.x(
            "INSERT INTO incidents (flag_key, headline, suspect_reason, detected_at, status) VALUES (?,?,?,?,?)",
            (top["flag_key"], finding.headline, top["reason"], time.time(), "open"),
        )
        self.store.audit(AGENT, "incident_detected", top["flag_key"], f"{finding.headline}. {top['reason']}")
        log.warning("Incident %d detected on %s: %s", iid, top["flag_key"], finding.headline)
        return iid

    def request_rollback(self, flag_key: str, reason: str) -> int | None:
        if self._pending(flag_key, "rollback"):
            return None
        rel = self.release_by_flag(flag_key)
        aid = self._new_approval(rel["id"] if rel else None, flag_key, "rollback", 0, reason, AGENT)
        now = time.time()
        self.store.x(
            "UPDATE incidents SET proposed_at=?, status='proposed' WHERE flag_key=? AND status='open'",
            (now, flag_key),
        )
        self.store.audit(AGENT, "rollback_proposed", flag_key, reason)
        log.warning("Rollback proposed for %s (approval %d): %s", flag_key, aid, reason)
        return aid

    def mitigation_stats(self) -> dict:
        rows = self.store.q("SELECT * FROM incidents ORDER BY id DESC")
        mitigated = [r for r in rows if r["status"] == "mitigated" and r["mitigated_at"]]
        times = [(r["mitigated_at"] - r["detected_at"]) / 60 for r in mitigated]
        waits = [(r["approved_at"] - r["proposed_at"]) / 60 for r in mitigated if r["proposed_at"] and r["approved_at"]]
        avg = statistics.mean(times) if times else None
        return {
            "incidents": rows,
            "mitigated": len(mitigated),
            "avg_agent_min": avg,
            "avg_approval_wait_min": statistics.mean(waits) if waits else None,
            "manual_baseline_min": MANUAL_BASELINE_MIN,
            "minutes_saved": (MANUAL_BASELINE_MIN - avg) if avg is not None else None,
        }

    # ------------------------------------------------------- human decides
    def decide(self, approval_id: int, approve: bool, decided_by: str, note: str = "") -> str:
        rows = self.store.q("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not rows or rows[0]["status"] != "pending":
            raise ValueError("This approval is no longer pending.")
        appr = rows[0]
        decided_by = decided_by or "Unknown approver"

        if not approve:
            self._set_approval(approval_id, "rejected", decided_by, note)
            if appr["kind"] == "launch" and appr["release_id"]:
                self.store.x("UPDATE releases SET status='rejected', updated_at=? WHERE id=?",
                             (time.time(), appr["release_id"]))
            self.store.audit(decided_by, f"rejected_{appr['kind']}", appr["flag_key"], note)
            log.info("%s rejected %s for %s", decided_by, appr["kind"], appr["flag_key"])
            return f"Rejected {appr['kind']} for {appr['flag_key']}."

        try:
            call = self._execute(appr)
        except FlagsmithError as exc:
            self.store.audit(decided_by, "flagsmith_error", appr["flag_key"], str(exc))
            log.error("Flagsmith call failed for %s: %s", appr["flag_key"], exc)
            raise  # approval stays pending so it can be retried

        self._set_approval(approval_id, "approved", decided_by, note)
        self.store.audit(decided_by, f"approved_{appr['kind']}", appr["flag_key"], note or "Approved", call)
        log.info("%s approved %s for %s: %s", decided_by, appr["kind"], appr["flag_key"], call)

        if appr["kind"] == "rollback":
            now = time.time()
            self.store.x(
                "UPDATE incidents SET approved_at=?, mitigated_at=?, status='mitigated' "
                "WHERE flag_key=? AND status!='mitigated'",
                (now, now, appr["flag_key"]),
            )
        return f"Approved {appr['kind']} for {appr['flag_key']} and executed in Flagsmith."

    def _execute(self, appr: dict) -> str:
        flag, kind, target = appr["flag_key"], appr["kind"], appr["target_percent"]
        rel = self.release_by_flag(flag)
        now = time.time()
        calls: list[str] = []

        if kind == "launch":
            calls.append(self.provider.ensure_flag(flag, rel["description"] or rel["feature_name"]))
            calls.append(self.provider.set_rollout(flag, target))
            calls.append(self.provider.set_enabled(flag, True))
            self.store.x(
                "UPDATE releases SET status='rolling', stage_index=0, rollout_percent=?, updated_at=? WHERE id=?",
                (target, now, rel["id"]),
            )
        elif kind == "advance":
            calls.append(self.provider.set_rollout(flag, target))
            status = "completed" if target >= 100 else "rolling"
            self.store.x(
                "UPDATE releases SET status=?, stage_index=stage_index+1, rollout_percent=?, updated_at=? WHERE id=?",
                (status, target, now, rel["id"]),
            )
        elif kind == "rollback":
            calls.append(self.provider.set_rollout(flag, 0))
            calls.append(self.provider.set_enabled(flag, False))
            self.store.kv_set(f"incident:{flag}", "0")
            if rel:
                self.store.x(
                    "UPDATE releases SET status='rolled_back', rollout_percent=0, updated_at=? WHERE id=?",
                    (now, rel["id"]),
                )
        return "; ".join(calls)

    def _set_approval(self, approval_id: int, status: str, decided_by: str, note: str) -> None:
        self.store.x(
            "UPDATE approvals SET status=?, decided_by=?, decision_comment=?, decided_at=? WHERE id=?",
            (status, decided_by, note, time.time(), approval_id),
        )

    # ------------------------------------------------------------ evidence
    def evidence_markdown(self, flag_key: str) -> str:
        rel = self.release_by_flag(flag_key)
        if not rel:
            return f"No release found for flag {flag_key}."
        report = json.loads(rel["report_json"])
        plan = " → ".join(f"{s}%" for s in report["stages"])
        lines = [
            f"# Release evidence: {rel['feature_name']}",
            "",
            f"- Flagsmith flag: `{flag_key}`",
            f"- Owner: {rel['owner']}",
            f"- Status: {rel['status']}",
            f"- Risk: {rel['risk_score']}/100 ({rel['risk_level']})",
            f"- Planned rollout: {plan}",
            "",
            "## AI risk narrative",
            "",
            rel["narrative"] or "—",
            "",
            "## Risk factors",
        ]
        if report["factors"]:
            lines += [f"- +{f['points']} {f['label']}: {f['reason']}" for f in report["factors"]]
        else:
            lines.append("- None")
        lines += ["", "## Approvals"]
        for a in self.store.q("SELECT * FROM approvals WHERE flag_key=? ORDER BY id", (flag_key,)):
            lines.append(
                f"- [{a['status']}] {a['kind']} → {a['target_percent']}% · requested by {a['requested_by']} "
                f"· decided by {a['decided_by'] or '—'} · note: {a['decision_comment'] or '—'}"
            )
        lines += ["", "## Incidents"]
        incidents = self.store.q("SELECT * FROM incidents WHERE flag_key=? ORDER BY id", (flag_key,))
        if incidents:
            for i in incidents:
                mins = f"{(i['mitigated_at'] - i['detected_at']) / 60:.2f} min" if i["mitigated_at"] else "open"
                lines.append(f"- {fmt_time(i['detected_at'])} · {i['headline']} · time to mitigate: {mins}")
        else:
            lines.append("- None")
        lines += ["", "## Audit trail"]
        for e in self.store.q("SELECT * FROM audit WHERE flag_key=? ORDER BY id", (flag_key,)):
            lines.append(
                f"- {fmt_time(e['ts'])} · {e['actor']} · {e['action']} · {e['detail']} · `{e['flagsmith_call'] or '—'}`"
            )
        lines += ["", "_Generated by ReleaseShield AI._"]
        return "\n".join(lines)
