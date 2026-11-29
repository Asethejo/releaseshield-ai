"""Gemini agent with function calling.

Gemini decides which Python tools to call, reads the results, and answers. Its only write tool is
propose_rollback, which queues an approval. It cannot change Flagsmith. Without a Gemini key, the
same tools run deterministically so the feature still works offline.
"""
from __future__ import annotations

import requests

from .logging_setup import get_logger

log = get_logger()
MAX_STEPS = 4

SYSTEM_PROMPT = (
    "You are ReleaseShield, a release-safety assistant for an engineering team. Answer questions about "
    "releases and live health by calling the tools; do not guess numbers. You cannot change production. "
    "If evidence supports a rollback, call propose_rollback with a specific reason; a human must approve it. "
    "Be concise and quote the numbers you used."
)

DECLARATIONS = [
    {
        "name": "list_releases",
        "description": "List all releases with status, risk level, risk score and current rollout percent.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "get_health",
        "description": "Current error rate, baseline error rate, p95 latency and the most likely incident cause.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "propose_rollback",
        "description": "Queue a rollback of a feature flag for HUMAN approval. This does not change Flagsmith.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "flag_key": {"type": "STRING", "description": "The flag key to roll back, e.g. ai-resume-scoring"},
                "reason": {"type": "STRING", "description": "Evidence-based reason for the rollback"},
            },
            "required": ["flag_key", "reason"],
        },
    },
]


class ReleaseGeminiAgent:
    def __init__(self, settings, store, agent, workflow):
        self.settings = settings
        self.store = store
        self.agent = agent
        self.workflow = workflow

    @property
    def online(self) -> bool:
        return bool(self.settings.gemini_api_key)

    @property
    def source_label(self) -> str:
        return f"Gemini ({self.settings.gemini_model})" if self.online else "Local tools (offline)"

    # ----------------------------------------------------------- main loop
    def ask(self, question: str) -> dict:
        if not self.online:
            return self._offline(question)

        contents = [{"role": "user", "parts": [{"text": question}]}]
        calls: list[dict] = []
        for _ in range(MAX_STEPS):
            data = self._post(contents)
            if data is None:
                result = self._offline(question)
                result["note"] = "Gemini could not be reached, so this answer uses the local tools."
                return result
            try:
                parts = data["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError, TypeError):
                result = self._offline(question)
                result["note"] = "Gemini returned an unexpected response, so this answer uses the local tools."
                return result

            function_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not function_calls:
                text = "".join(p.get("text", "") for p in parts).strip()
                return {"answer": text or "(empty response)", "tool_calls": calls, "source": self.source_label}

            contents.append({"role": "model", "parts": parts})
            responses = []
            for fc in function_calls:
                args = fc.get("args", {}) or {}
                result = self._run_tool(fc["name"], args)
                calls.append({"name": fc["name"], "args": args, "result": result})
                responses.append({"functionResponse": {"name": fc["name"], "response": {"result": result}}})
            contents.append({"role": "user", "parts": responses})

        return {
            "answer": "I stopped after several tool calls without a final answer. Try a narrower question.",
            "tool_calls": calls,
            "source": self.source_label,
        }

    # --------------------------------------------------------------- tools
    def _run_tool(self, name: str, args: dict):
        try:
            if name == "list_releases":
                return self.store.q(
                    "SELECT feature_name, flag_key, status, risk_level, risk_score, rollout_percent "
                    "FROM releases ORDER BY id DESC"
                )
            if name == "get_health":
                f = self.agent.detect_incident()
                return {
                    "detected": f.detected,
                    "headline": f.headline,
                    "current_error_rate": f"{f.current_error_rate:.2%}",
                    "baseline_error_rate": f"{f.baseline_error_rate:.2%}",
                    "p95_ms": round(f.p95_ms),
                    "suspects": [{"flag_key": s["flag_key"], "reason": s["reason"]} for s in f.suspects[:3]],
                }
            if name == "propose_rollback":
                flag = str(args.get("flag_key", "")).strip()
                if not self.workflow.release_by_flag(flag):
                    return {"error": f"No release uses flag '{flag}'."}
                aid = self.workflow.request_rollback(flag, str(args.get("reason", "Proposed by Gemini agent")))
                return {
                    "queued": aid is not None,
                    "approval_id": aid,
                    "note": "Waiting for human approval in the Approvals tab." if aid else "A rollback is already pending.",
                }
            return {"error": f"Unknown tool '{name}'."}
        except Exception as exc:  # a tool failure must never crash the chat
            log.exception("Tool %s failed", name)
            return {"error": str(exc)}

    # ------------------------------------------------------------- transport
    def _post(self, contents: list[dict]) -> dict | None:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.settings.gemini_model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": contents,
            "tools": [{"functionDeclarations": DECLARATIONS}],
        }
        try:
            resp = requests.post(url, params={"key": self.settings.gemini_api_key}, json=body, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            log.error("Gemini request failed: %s", exc)
            return None

    # --------------------------------------------------------------- offline
    def _offline(self, question: str) -> dict:
        health = self._run_tool("get_health", {})
        releases = self._run_tool("list_releases", {})
        calls = [
            {"name": "get_health", "args": {}, "result": health},
            {"name": "list_releases", "args": {}, "result": releases},
        ]
        active = [r for r in releases if isinstance(r, dict) and r.get("status") == "rolling"]
        lines = [f"Health: {health.get('headline', 'unknown')}."]
        if active:
            lines.append("Rolling out: " + ", ".join(
                f"{r['feature_name']} at {r['rollout_percent']}%" for r in active) + ".")
        else:
            lines.append("No rollouts are in progress.")
        if health.get("detected") and health.get("suspects"):
            top = health["suspects"][0]
            lines.append(
                f"Most likely cause: {top['flag_key']} ({top['reason']}). "
                "Use Propose rollback in Live Monitor to queue it for human approval."
            )
        return {"answer": " ".join(lines), "tool_calls": calls, "source": self.source_label}
