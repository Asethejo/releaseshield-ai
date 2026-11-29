"""The AI agent: writes release briefs and acts as incident detective.

The agent never changes Flagsmith directly. It produces findings and proposals; the workflow queues
them for a human, and only an approval triggers a Flagsmith call.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import requests


@dataclass
class IncidentFinding:
    detected: bool
    samples: int
    current_error_rate: float
    baseline_error_rate: float
    p95_ms: float
    headline: str
    suspects: list[dict] = field(default_factory=list)


class ReleaseAgent:
    RECENT_TICKS = 3
    BASELINE_TICKS = 21

    def __init__(self, store, settings):
        self.store = store
        self.settings = settings

    # ------------------------------------------------------------------ briefs
    def narrate_risk(self, req, report) -> tuple[str, str]:
        """Return (brief, source). Uses Gemini when configured, otherwise a deterministic template."""
        prompt = (
            "You are a release-safety assistant. Write a 3-sentence release brief for an engineering "
            "manager. Be specific, calm and actionable. No markdown.\n"
            f"Feature: {req.feature_name}\nDescription: {req.description}\n"
            f"Risk score: {report.score}/100 ({report.level}).\n"
            "Risk factors: " + "; ".join(f"{f.label} (+{f.points}): {f.reason}" for f in report.factors) + "\n"
            f"Proposed rollout stages: {report.stages}. Every stage needs human approval and a health gate."
        )
        text = self._gemini(prompt)
        if text:
            return text, f"Gemini ({self.settings.gemini_model})"
        return self._template(req, report), "Rule engine"

    def _template(self, req, report) -> str:
        top = sorted(report.factors, key=lambda f: -f.points)[:3]
        drivers = ", ".join(f.label.lower() for f in top) or "no major risk drivers"
        stages = " → ".join(f"{s}%" for s in report.stages)
        return (
            f"{req.feature_name} scores {report.score}/100 ({report.level} risk). "
            f"Main drivers: {drivers}. "
            f"Recommended rollout: {stages}, with a health gate and human approval before each stage."
        )

    def _gemini(self, prompt: str) -> str | None:
        key = self.settings.gemini_api_key
        if not key:
            return None
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.settings.gemini_model}:generateContent"
        try:
            resp = requests.post(
                url,
                params={"key": key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=20,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (requests.RequestException, KeyError, IndexError, ValueError):
            return None

    # --------------------------------------------------------- incident detective
    def detect_incident(self) -> IncidentFinding:
        rows = self.store.recent_metrics(self.RECENT_TICKS + self.BASELINE_TICKS)
        if len(rows) < 5:
            return IncidentFinding(False, len(rows), 0.0, 0.0, 0.0, "Collecting baseline traffic…")

        recent = rows[-self.RECENT_TICKS:]
        baseline = rows[:-self.RECENT_TICKS]
        current = _rate(recent)
        base = _rate(baseline)
        p95 = sum(r["p95_ms"] for r in recent) / len(recent)
        detected = current >= max(0.02, base * 2)

        suspects: list[dict] = []
        if detected:
            flags: set[str] = set()
            for r in recent:
                flags |= set(json.loads(r["flag_requests"]).keys())
            for flag in flags:
                exposed = sum(json.loads(r["flag_requests"]).get(flag, 0) for r in recent)
                failed = sum(json.loads(r["flag_errors"]).get(flag, 0) for r in recent)
                if exposed == 0:
                    continue
                flag_rate = failed / exposed
                delta = flag_rate - base
                if delta > 0.01:
                    suspects.append({
                        "flag_key": flag,
                        "error_rate": flag_rate,
                        "delta": delta,
                        "reason": f"{flag_rate:.1%} error rate for exposed users vs {base:.1%} baseline",
                    })
            suspects.sort(key=lambda s: -s["delta"])
            headline = f"Incident: error rate {current:.1%} is {current / max(base, 1e-6):.1f}× baseline"
        else:
            headline = f"Healthy: error rate {current:.2%} vs baseline {base:.2%}"

        return IncidentFinding(detected, len(rows), current, base, p95, headline, suspects)


def _rate(rows: list[dict]) -> float:
    requests_total = sum(r["requests"] for r in rows)
    return sum(r["errors"] for r in rows) / requests_total if requests_total else 0.0
