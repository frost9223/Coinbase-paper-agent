"""Run Phase 1 QA without inheriting application credentials or dispatching CI.

Dependencies must already be installed. PostgreSQL is opt-in and must be a
disposable local service matching the fixture in platform-tests.yml.
"""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true",
                        help="also test against the disposable loopback PostgreSQL fixture")
    parser.add_argument("--browser-executable", type=Path,
                        help="use an already installed compatible Chromium executable")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="north-qa-") as tmp:
        directory = Path(tmp)
        home = directory / "home"
        home.mkdir()
        # Do not copy provider tokens, database URLs, proxies, or application settings.
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL")
               if key in os.environ}
        env.update(
            HOME=str(home), USERPROFILE=str(home),
            TMPDIR=tmp, TEMP=tmp, TMP=tmp,
            PYTHONNOUSERSITE="1",
            DATABASE_URL="sqlite:///" + str(directory / "app.sqlite3"),
            NORTH_SESSION_SECRET=secrets.token_urlsafe(40),
            NORTH_LOCAL_HTTP="1", NORTH_STRIPE_TEST="0",
            NORTH_AI_ENABLED="0", NORTH_MAIL_MODE="local",
            SUPABASE_URL="", SUPABASE_PUBLISHABLE_KEY="",
        )
        # Chromium may already be installed in the normal Playwright cache.
        cache = Path.home() / ".cache" / "ms-playwright"
        if sys.platform == "darwin":
            cache = Path.home() / "Library" / "Caches" / "ms-playwright"
        elif os.name == "nt":
            cache = Path.home() / "AppData" / "Local" / "ms-playwright"
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)
        if args.browser_executable:
            env["BROWSER_EXECUTABLE"] = str(args.browser_executable.resolve())

        unit = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
        stages = [
            ("Paper engine", ["node", "--experimental-default-type=module", "--test",
                              "tests/paper_regression.mjs"], {}),
            ("Flask / SQLite", unit, {}),
        ]
        if args.postgres:
            stages.append(("PostgreSQL", unit, {
                "NORTH_TEST_PG_URL":
                    "postgresql+psycopg://north_test:disposable_test_password@127.0.0.1:5432/north_test"
            }))
        stages.extend([
            ("Loopback SMTP", [sys.executable, "tests/smtp_smoke.py"], {}),
            ("Browser", [sys.executable, "tests/browser_smoke.py"], {}),
            ("Live check proof", [sys.executable, "tests/live_smoke_local.py"], {}),
        ])
        results = {}
        for label, command, extra in stages:
            print("\n=== " + label + " ===", flush=True)
            try:
                completed = subprocess.run(command, cwd=ROOT, env={**env, **extra},
                                           timeout=300, check=False)
                results[label] = "PASS" if completed.returncode == 0 else "FAIL"
            except (OSError, subprocess.TimeoutExpired):
                results[label] = "BLOCKED"

        if not args.postgres:
            results["PostgreSQL"] = "NOT RUN (explicit disposable fixture required)"
        print("\n=== QA summary ===")
        for label, status in results.items():
            print(f"{label}: {status}")
        if any(status in ("FAIL", "BLOCKED") for status in results.values()):
            return 1
        # A partial run is not full Phase 1 acceptance.
        return 0 if args.postgres else 2


if __name__ == "__main__":
    raise SystemExit(main())
