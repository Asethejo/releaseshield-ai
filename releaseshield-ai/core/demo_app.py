"""The protected application: a job portal whose AI resume scorer sits behind a Flagsmith flag.

Rollouts use stable hash bucketing, so a 25% rollout exposes the same 25% of users on every request.
"""
from __future__ import annotations

import hashlib

DEMO_FLAG = "ai-resume-scoring"
SKILL_TERMS = ("python", "sql", "docker", "kubernetes", "aws", "fastapi", "react", "machine learning", "ci/cd", "api")


def bucket(flag_key: str, user_id: str) -> int:
    digest = hashlib.sha256(f"{flag_key}:{user_id}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def is_exposed(flag_key: str, user_id: str, enabled: bool, rollout: int) -> bool:
    return bool(enabled) and rollout > 0 and bucket(flag_key, user_id) < rollout


def keyword_score(text: str) -> int:
    lowered = text.lower()
    hits = sum(1 for term in SKILL_TERMS if term in lowered)
    return min(100, hits * 12)


def score_resume(user_id: str, resume_text: str, flag_state: dict, degraded: bool = False) -> dict:
    """Return the experience this candidate gets, driven entirely by the Flagsmith flag state."""
    exposed = is_exposed(DEMO_FLAG, user_id, flag_state.get("enabled", False), flag_state.get("rollout", 0))
    base = keyword_score(resume_text)

    if exposed and not degraded:
        return {
            "variant": "ai",
            "score": min(100, round(base * 1.15 + 8)),
            "exposed": True,
            "message": "AI resume scorer (model-based; simulated locally in this demo).",
        }
    if exposed and degraded:
        return {
            "variant": "fallback",
            "score": base,
            "exposed": True,
            "message": "AI scorer timed out, so the app served the keyword fallback. The candidate saw no error.",
        }
    return {
        "variant": "control",
        "score": base,
        "exposed": False,
        "message": "Standard keyword scoring (flag not exposed to this candidate).",
    }
