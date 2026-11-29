"""Flagsmith CLI backend.

Every flag change is executed by the official `flagsmith` command-line tool (v2+), so the audit trail
records real CLI commands. Reads use the Edge API, which is what the protected application uses at runtime.

Setup: install the CLI, then run `flagsmith init` once in the project folder to bind it to your
project and environment (this writes flagsmith.json). Set FLAGSMITH_BACKEND=cli in .env.
"""
from __future__ import annotations

import os
import subprocess
from typing import Callable

from .config import ROOT, Settings
from .flagsmith_provider import FlagsmithError, LiveFlagsmith
from .logging_setup import get_logger

log = get_logger()

Runner = Callable[[list[str]], tuple[int, str, str]]


class CliFlagsmith(LiveFlagsmith):
    mode = "live-cli"

    def __init__(self, settings: Settings, cli_path: str | None = None, runner: Runner | None = None):
        super().__init__(settings)
        self.management_key = settings.flagsmith_management_key
        self.cli = cli_path or os.environ.get("FLAGSMITH_CLI_PATH", "flagsmith")
        self.runner: Runner = runner or self._default_runner

    # ------------------------------------------------------------ execution
    def _env(self) -> dict:
        env = os.environ.copy()
        env["FLAGSMITH_API_KEY"] = self.management_key or ""
        env["FLAGSMITH_ENVIRONMENT_KEY"] = self.env_key or ""
        return env

    def _default_runner(self, args: list[str]) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                [self.cli, *args],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(ROOT),
                env=self._env(),
            )
        except FileNotFoundError as exc:
            raise FlagsmithError(
                "Flagsmith CLI not found. Install it (see README) or set FLAGSMITH_CLI_PATH."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise FlagsmithError("Flagsmith CLI timed out after 60 seconds.") from exc
        return proc.returncode, proc.stdout, proc.stderr

    def _run(self, args: list[str]) -> str:
        code, out, err = self.runner(args)
        if code != 0:
            detail = (err or out or "no output").strip()[:300]
            raise FlagsmithError(f"flagsmith {' '.join(args)} failed (exit {code}): {detail}")
        log.info("flagsmith %s", " ".join(args))
        return out.strip()

    def cli_version(self) -> str:
        return self._run(["--version"])

    # ------------------------------------------------------- FlagsmithProvider
    def ensure_flag(self, key: str, description: str) -> str:
        if key in self.get_flags():
            return f"feature '{key}' already exists"
        self._run(["feature", "create", key, "--value", "0", "--description", description])
        return f"flagsmith feature create {key} --value 0"

    def set_enabled(self, key: str, enabled: bool) -> str:
        verb = "enable" if enabled else "disable"
        self._run(["flag", verb, key])
        return f"flagsmith flag {verb} {key}"

    def set_rollout(self, key: str, percent: int) -> str:
        value = str(int(percent))
        self._run(["flag", "update", key, "--value", value])
        return f"flagsmith flag update {key} --value {value}"
