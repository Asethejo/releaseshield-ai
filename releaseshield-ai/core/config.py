"""Runtime configuration. Every key is optional: with none set, the app runs in simulated Flagsmith mode."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    flagsmith_management_key: str | None
    flagsmith_project_id: str | None
    flagsmith_environment_key: str | None
    gemini_api_key: str | None
    gemini_model: str
    db_path: str
    flagsmith_backend: str = "api"  # "api" (Management API) or "cli" (flagsmith command-line tool)

    @property
    def flagsmith_live(self) -> bool:
        return all([
            self.flagsmith_management_key,
            self.flagsmith_project_id,
            self.flagsmith_environment_key,
        ])


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def load_settings() -> Settings:
    return Settings(
        flagsmith_management_key=_env("FLAGSMITH_MANAGEMENT_KEY"),
        flagsmith_project_id=_env("FLAGSMITH_PROJECT_ID"),
        flagsmith_environment_key=_env("FLAGSMITH_ENVIRONMENT_KEY"),
        gemini_api_key=_env("GEMINI_API_KEY"),
        gemini_model=_env("GEMINI_MODEL") or "gemini-2.0-flash",
        db_path=_env("RELEASESHIELD_DB") or str(ROOT / "data" / "releaseshield.db"),
        flagsmith_backend=(_env("FLAGSMITH_BACKEND") or "api").lower(),
    )
