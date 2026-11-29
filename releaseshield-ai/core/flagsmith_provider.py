"""Flag backends.

SimulatedFlagsmith runs fully offline with the same semantics, so the demo works without an account.
LiveFlagsmith calls the real Flagsmith Management API (writes) and Edge API (reads).
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod

import requests

from .config import Settings
from .store import Store


class FlagsmithError(RuntimeError):
    """Raised when Flagsmith rejects a change or cannot be reached."""


class FlagsmithProvider(ABC):
    mode = "abstract"

    @abstractmethod
    def ensure_flag(self, key: str, description: str) -> str: ...

    @abstractmethod
    def set_enabled(self, key: str, enabled: bool) -> str: ...

    @abstractmethod
    def set_rollout(self, key: str, percent: int) -> str: ...

    @abstractmethod
    def get_flags(self) -> dict[str, dict]: ...


class SimulatedFlagsmith(FlagsmithProvider):
    mode = "simulated"

    def __init__(self, store: Store):
        self.store = store

    def ensure_flag(self, key: str, description: str) -> str:
        self.store.x(
            "INSERT OR IGNORE INTO flags (flag_key, description, enabled, rollout, updated_at) VALUES (?,?,0,0,?)",
            (key, description, time.time()),
        )
        return f"POST /api/v1/projects/{{project}}/features/ name={key} (simulated)"

    def set_enabled(self, key: str, enabled: bool) -> str:
        self._update(key, enabled=int(enabled))
        return f"PATCH /api/v1/featurestates/{key}/ enabled={str(enabled).lower()} (simulated)"

    def set_rollout(self, key: str, percent: int) -> str:
        self._update(key, rollout=int(percent))
        return f"PATCH /api/v1/featurestates/{key}/ value={int(percent)} (simulated)"

    def get_flags(self) -> dict[str, dict]:
        rows = self.store.q("SELECT flag_key, enabled, rollout FROM flags ORDER BY flag_key")
        return {r["flag_key"]: {"enabled": bool(r["enabled"]), "rollout": r["rollout"]} for r in rows}

    def _update(self, key: str, **fields) -> None:
        assignments = ", ".join(f"{column}=?" for column in fields)
        self.store.x(
            f"UPDATE flags SET {assignments}, updated_at=? WHERE flag_key=?",
            (*fields.values(), time.time(), key),
        )


class LiveFlagsmith(FlagsmithProvider):
    mode = "live"
    API = "https://api.flagsmith.com/api/v1"
    EDGE = "https://edge.api.flagsmith.com/api/v1"

    def __init__(self, settings: Settings):
        self.project_id = settings.flagsmith_project_id
        self.env_key = settings.flagsmith_environment_key
        self.http = requests.Session()
        self.http.headers.update({
            "Authorization": f"Api-Key {settings.flagsmith_management_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        self._ids: dict[str, int] = {}

    def ensure_flag(self, key: str, description: str) -> str:
        self._refresh_ids()
        if key in self._ids:
            return f"feature '{key}' already exists"
        self._call(
            "POST",
            f"{self.API}/projects/{self.project_id}/features/",
            json={"name": key, "description": description, "type": "STANDARD"},
        )
        self._refresh_ids()
        return f"POST /api/v1/projects/{self.project_id}/features/ name={key}"

    def set_enabled(self, key: str, enabled: bool) -> str:
        state_id = self._state_id(key)
        self._call("PATCH", f"{self.API}/featurestates/{state_id}/", json={"enabled": enabled})
        return f"PATCH /api/v1/featurestates/{state_id}/ enabled={str(enabled).lower()}"

    def set_rollout(self, key: str, percent: int) -> str:
        state_id = self._state_id(key)
        payload = {"feature_state_value": {"type": "unicode", "string_value": str(int(percent))}}
        self._call("PATCH", f"{self.API}/featurestates/{state_id}/", json=payload)
        return f"PATCH /api/v1/featurestates/{state_id}/ value={int(percent)}"

    def get_flags(self) -> dict[str, dict]:
        try:
            resp = requests.get(
                f"{self.EDGE}/flags/",
                headers={"X-Environment-Key": self.env_key},
                timeout=15,
            )
        except requests.RequestException as exc:
            raise FlagsmithError(f"Could not reach Flagsmith Edge API: {exc}") from exc
        if resp.status_code >= 400:
            raise FlagsmithError(f"Flagsmith Edge API returned {resp.status_code}: {resp.text[:200]}")
        flags = {}
        for item in resp.json():
            flags[item["feature"]["name"]] = {
                "enabled": bool(item.get("enabled")),
                "rollout": _to_percent(item.get("feature_state_value")),
            }
        return flags

    # --- helpers
    def _call(self, method: str, url: str, **kwargs) -> dict:
        try:
            resp = self.http.request(method, url, timeout=15, **kwargs)
        except requests.RequestException as exc:
            raise FlagsmithError(f"Could not reach Flagsmith: {exc}") from exc
        if resp.status_code >= 400:
            raise FlagsmithError(f"Flagsmith {resp.status_code} on {method} {url}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    def _refresh_ids(self) -> None:
        url = f"{self.API}/environments/{self.env_key}/featurestates/"
        ids: dict[str, int] = {}
        while url:
            page = self._call("GET", url)
            for state in page.get("results", []):
                ids[state["feature"]["name"]] = state["id"]
            url = page.get("next")
        self._ids = ids

    def _state_id(self, key: str) -> int:
        if key not in self._ids:
            self._refresh_ids()
        if key not in self._ids:
            raise FlagsmithError(f"Feature '{key}' does not exist in this environment yet.")
        return self._ids[key]


def _to_percent(value) -> int:
    try:
        return max(0, min(100, int(str(value))))
    except (TypeError, ValueError):
        return 0


def make_provider(settings: Settings, store: Store) -> FlagsmithProvider:
    if settings.flagsmith_live:
        if settings.flagsmith_backend == "cli":
            from .flagsmith_cli import CliFlagsmith  # local import avoids a circular import

            return CliFlagsmith(settings)
        return LiveFlagsmith(settings)
    return SimulatedFlagsmith(store)
