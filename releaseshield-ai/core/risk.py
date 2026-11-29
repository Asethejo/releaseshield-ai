"""Explainable release-risk scoring. Deterministic rules, so every point can be audited by a human."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

AI_PATTERN = re.compile(r"\b(ai|llm|model|gemini|gpt|machine learning)\b", re.IGNORECASE)


@dataclass
class ReleaseRequest:
    feature_name: str
    flag_key: str
    description: str = ""
    owner: str = "unknown"
    lines_changed: int = 0
    test_pass_rate: int = 100
    external_dependency: bool = False
    touches_payments: bool = False
    db_migration: bool = False


@dataclass
class RiskFactor:
    label: str
    points: int
    reason: str


@dataclass
class RiskReport:
    score: int
    level: str
    factors: list[RiskFactor] = field(default_factory=list)
    safeguards: list[str] = field(default_factory=list)
    stages: list[int] = field(default_factory=list)


def _band(score: int) -> tuple[str, list[int]]:
    """Map a score to a risk level and the rollout stages it requires."""
    if score < 30:
        return "Low", [25, 100]
    if score < 60:
        return "Medium", [10, 25, 50, 100]
    if score < 80:
        return "High", [5, 10, 25, 50, 100]
    return "Critical", [1, 5, 10, 25, 50, 100]


def assess(req: ReleaseRequest) -> RiskReport:
    factors: list[RiskFactor] = []
    safeguards: list[str] = ["Health gate before every stage: error rate must stay under 2× baseline"]

    if req.lines_changed > 1000:
        factors.append(RiskFactor("Large change set", 25, f"{req.lines_changed:,} lines changed"))
    elif req.lines_changed > 300:
        factors.append(RiskFactor("Sizeable change set", 15, f"{req.lines_changed:,} lines changed"))
    elif req.lines_changed > 50:
        factors.append(RiskFactor("Moderate change set", 8, f"{req.lines_changed:,} lines changed"))

    if req.test_pass_rate < 70:
        factors.append(RiskFactor("Weak test signal", 25, f"Only {req.test_pass_rate}% of tests passing"))
        safeguards.append("Block rollout until the regression suite is green")
    elif req.test_pass_rate < 90:
        factors.append(RiskFactor("Partial test signal", 12, f"{req.test_pass_rate}% of tests passing"))
        safeguards.append("Run the full regression suite before stage 1")

    if req.external_dependency:
        factors.append(RiskFactor(
            "External dependency", 15,
            "Latency and outages in a third-party service reach users directly",
        ))
        safeguards.append("Timeout plus fallback path for the external call")

    if req.touches_payments:
        factors.append(RiskFactor("Sensitive data or payments", 20, "Errors here have financial or privacy impact"))
        safeguards.append("Release-manager sign-off recommended (advisory)")

    if req.db_migration:
        factors.append(RiskFactor("Database migration", 15, "Schema changes cannot be undone by flipping a flag"))
        safeguards.append("Expand-and-contract migration so the flag can be turned off safely")

    if AI_PATTERN.search(f"{req.feature_name} {req.description}"):
        factors.append(RiskFactor("Non-deterministic AI behaviour", 12, "Model output varies and calls can time out"))
        safeguards.append("Deterministic fallback when the model errors or times out")

    score = min(100, sum(f.points for f in factors))
    level, stages = _band(score)
    return RiskReport(score=score, level=level, factors=factors, safeguards=safeguards, stages=stages)
