# Testing North Signal

[Project overview](../README.md) · [Development setup](development.md) · [Contributing](../CONTRIBUTING.md)

## Run checks locally

Run all commands from the repository root. On Windows, use `.\.venv\Scripts\python.exe` in place of `python` if your virtual environment is not active.

Use the project's Python virtual environment, a current Node.js 22 or 24 LTS
release, and OpenSSL. Install the test dependencies and Chromium, then run local QA.

```sh
python -m pip install -r requirements-render.txt playwright aiosmtpd==1.4.6
python -m playwright install chromium
python tests/run_local_qa.py
```

The runner uses temporary test data and a disposable browser profile. It leaves
provider credentials out of the test environment. If a compatible Chromium is
already installed, skip the Chromium install and run
`python tests/run_local_qa.py --browser-executable /path/to/chromium`.

With the default command, exit code `2` means all selected stages passed and
PostgreSQL was skipped. To include PostgreSQL, start a disposable PostgreSQL 16
instance bound only to `127.0.0.1:5432` with the database and test credentials
from Platform checks, then run `python tests/run_local_qa.py --postgres`.
Exit code `0` means all stages passed. Exit code `1` means a stage failed or
was blocked. [Platform checks fixture](../.github/workflows/platform-tests.yml)

## Individual checks

To run a check on its own, choose the relevant command.

```sh
node --test tests/paper_regression.mjs
python -m unittest discover -s tests -v
python tests/browser_smoke.py
python tests/smtp_smoke.py
```

## GitHub Actions

[Platform checks](../.github/workflows/platform-tests.yml) run when a pull request opens, receives new commits, reopens, or becomes ready for review. They also run on every push to `main` and support manual runs. The workflow tests the paper engine on Node.js 22 and 24, then checks SQLite, PostgreSQL, local SMTP, and browser behavior. Pull requests and pushes to `main` also run [Backup and Recovery Checks](../.github/workflows/recovery-tests.yml) after the platform job succeeds. Main-push runs verify the exact merged revision independently of PR checks, using disposable local fixtures; they do not call the hosted service or mail provider. The separate hosted guest check below remains manual.

The [Live paper-flow check](../.github/workflows/live-smoke.yml) runs manually against a hosted site. The local runner tests its behavior against a temporary server. A local pass does not establish that a deployed service is healthy.

## What the tests cover

The Python suite creates temporary SQLite databases. With `NORTH_TEST_PG_URL` pointing at a disposable loopback PostgreSQL instance, the same checks run in isolated per-test schemas. They cover migrations, calculations, comparable strategy results, paid-feature access, password/session handling, CSRF, concurrent quotas, checkout validation, signed Stripe events, retries, revocation and AI failure handling. Additional checks cover the populated account migration, single-use codes, recovery responses, worker retries, concurrent redemption and old-session invalidation. Provider tests use fixtures.

Set `BROWSER_EXECUTABLE` to use an existing compatible Chromium binary. To verify an upgrade, set `NORTH_LEGACY_PROJECT` to an unpacked copy of the original repository revision. The test first creates a portfolio in the original app, then switches the same origin to this build, compares exports, exercises fills and settings, and restores the original JSON. It also registers and verifies a test account, resets its password through the local inbox, checks an old browser session, and tests report controls and layout at 320, 390 and 1440 pixels.

The [SMTP smoke test](../tests/smtp_smoke.py) runs a temporary loopback relay with a disposable certificate.
It checks STARTTLS and implicit TLS. With sample-only and invitation-only modes both enabled, a separate
`deliver-account-mail --watch` process delivers verification and password reset messages over STARTTLS.
The web app must accept both codes and invalidate the old session. The test uses temporary SQLite storage
and synthetic accounts. It never contacts an email provider.

## Hosted guest checks

For an authorized guest check, set `SITE` to the site origin. Run `python tests/live_smoke.py "$SITE" --sample-only` when the simulator is paused, or omit the flag for the standard 12-step paper flow after separate authorization. The **Live paper-flow check** workflow has an equivalent **Expect sample-only mode** checkbox. Add `--invite-only` when invitations are enabled, including alongside `--sample-only` during the pause. Either restricted flag alone expects eight passes and one intentional skip; both flags expect nine passes and one intentional skip. The hosted restricted check blocks unexpected browser requests and never sends active direct-market denial probes. Those probes run against the disposable local fixture; verify live denial separately only with authorization. Selecting the expected mode does not change the site.

Before enabling invitations, add `--account-email offline` to the sample-only check to verify
the intended pause in recovery email. Use `--account-email available` to check the forms after
approved configuration. Both options expect nine passes and one intentional direct-market-probe skip, without requesting a code.
See the [guest check instructions](invitation-only-beta.md#check-account-email-before-enabling-invitations).
