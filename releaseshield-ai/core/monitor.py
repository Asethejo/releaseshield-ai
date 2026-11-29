"""Simulated production traffic.

In production, the application would push real request events here. The detection logic in agent.py
reads the same metrics table either way. Errors are attributed to the flag that caused them, which is
what powers the incident detective.
"""
from __future__ import annotations

import json
import random
import time

from .demo_app import is_exposed

BASE_ERROR_RATE = 0.004        # healthy background error rate
INCIDENT_ERROR_RATE = 0.35     # error rate for users exposed to a broken feature
MAX_STORED_TICKS = 400


class TrafficSimulator:
    def __init__(self, store, provider, requests_per_tick: int = 600):
        self.store = store
        self.provider = provider
        self.requests_per_tick = requests_per_tick

    def tick(self, n: int = 1) -> None:
        for _ in range(n):
            self._tick()

    def _tick(self) -> None:
        flags = self.provider.get_flags()
        incidents = {k for k in flags if self.store.kv_get(f"incident:{k}") == "1"}
        live = {k: v for k, v in flags.items() if v["enabled"] and v["rollout"] > 0}
        exposure = {k: 0 for k in live}
        attributed = {k: 0 for k in live}
        total_errors = 0

        for _ in range(self.requests_per_tick):
            user = f"user-{random.randrange(1_000_000)}"
            exposed = [k for k, v in live.items() if is_exposed(k, user, v["enabled"], v["rollout"])]
            for k in exposed:
                exposure[k] += 1
            broken = [k for k in exposed if k in incidents]
            if broken and random.random() < INCIDENT_ERROR_RATE:
                attributed[broken[0]] += 1
                total_errors += 1
            elif random.random() < BASE_ERROR_RATE:
                total_errors += 1

        broken_share = sum(exposure[k] for k in live if k in incidents) / self.requests_per_tick
        p95 = 180 + random.gauss(0, 10) + 900 * broken_share

        self.store.x(
            "INSERT INTO metrics (ts, requests, errors, p95_ms, flag_requests, flag_errors) VALUES (?,?,?,?,?,?)",
            (time.time(), self.requests_per_tick, total_errors, round(p95, 1),
             json.dumps(exposure), json.dumps(attributed)),
        )
        self.store.x(
            "DELETE FROM metrics WHERE id NOT IN (SELECT id FROM metrics ORDER BY id DESC LIMIT ?)",
            (MAX_STORED_TICKS,),
        )
