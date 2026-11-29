"""Verify your live Flagsmith setup before recording the demo.

Usage (from the project root):
    python scripts/check_flagsmith.py            # checks the backend set in .env (FLAGSMITH_BACKEND)
    python scripts/check_flagsmith.py --cli      # force the Flagsmith CLI backend
    python scripts/check_flagsmith.py --probe    # also creates, toggles and disables a probe flag

The probe flag is 'releaseshield-probe'. Delete it from the Flagsmith dashboard afterwards.
"""
import dataclasses
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import load_settings  # noqa: E402
from core.flagsmith_cli import CliFlagsmith  # noqa: E402
from core.flagsmith_provider import FlagsmithError, LiveFlagsmith  # noqa: E402

PROBE = "releaseshield-probe"


def ok(msg):
    print(f"  [PASS] {msg}")


def fail(msg):
    print(f"  [FAIL] {msg}")
    sys.exit(1)


def wait_for(provider, key, expected_enabled, attempts=10):
    """The Edge API caches flags briefly, so poll until the change is visible."""
    for _ in range(attempts):
        state = provider.get_flags().get(key)
        if state and state["enabled"] == expected_enabled:
            return state
        time.sleep(1.5)
    return provider.get_flags().get(key)


def main():
    print("ReleaseShield: Flagsmith connectivity check\n")
    settings = load_settings()
    if "--cli" in sys.argv:
        settings = dataclasses.replace(settings, flagsmith_backend="cli")
    print(f"Backend: {settings.flagsmith_backend}\n")

    missing = [
        name for name, value in [
            ("FLAGSMITH_MANAGEMENT_KEY", settings.flagsmith_management_key),
            ("FLAGSMITH_PROJECT_ID", settings.flagsmith_project_id),
            ("FLAGSMITH_ENVIRONMENT_KEY", settings.flagsmith_environment_key),
        ] if not value
    ]
    if missing:
        fail(f"Missing in .env: {', '.join(missing)}")
    ok("All three Flagsmith values are set")

    if settings.flagsmith_backend == "cli":
        provider = CliFlagsmith(settings)
        try:
            ok(f"Flagsmith CLI found: {provider.cli_version()}")
        except FlagsmithError as exc:
            fail(f"CLI: {exc}")
        try:
            provider._run(["flag", "list"])
            ok("CLI authenticated and bound to your project (flagsmith flag list)")
        except FlagsmithError as exc:
            fail(f"CLI: {exc}. Run 'flagsmith init' in this folder and check your keys.")
    else:
        provider = LiveFlagsmith(settings)

    try:
        flags = provider.get_flags()
        ok(f"Edge API reachable. Environment has {len(flags)} flag(s)")
    except FlagsmithError as exc:
        fail(f"Edge API: {exc}")

    if settings.flagsmith_backend != "cli":
        try:
            provider._refresh_ids()
            ok(f"Management API authenticated. Feature states visible: {len(provider._ids)}")
        except FlagsmithError as exc:
            fail(f"Management API: {exc}. Check FLAGSMITH_MANAGEMENT_KEY and FLAGSMITH_PROJECT_ID.")

    if "--probe" in sys.argv:
        print("\nProbe: create, enable at 50%, verify, disable")
        try:
            print("   ", provider.ensure_flag(PROBE, "ReleaseShield connectivity probe"))
            print("   ", provider.set_rollout(PROBE, 50))
            print("   ", provider.set_enabled(PROBE, True))
            state = wait_for(provider, PROBE, True)
            if state and state["enabled"]:
                ok(f"Flag visible on Edge as enabled (rollout {state['rollout']}%)")
            else:
                fail("Flag did not show as enabled on Edge within 15 s")
            print("   ", provider.set_enabled(PROBE, False))
            wait_for(provider, PROBE, False)
            ok("Flag disabled again. Delete 'releaseshield-probe' in the dashboard when done.")
        except FlagsmithError as exc:
            fail(f"Write test: {exc}")

    print("\nAll checks passed. Keep the Flagsmith dashboard visible for the demo.")


if __name__ == "__main__":
    main()
