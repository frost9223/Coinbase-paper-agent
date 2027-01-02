# Free private beta

The invitation switch is off by default. Keep `NORTH_SAMPLE_ONLY=1` while data rights are pending. Accepting an invitation can reserve access during the pause. Only a separate, approved release can resume the simulator.

## Access rules

| Sample only | Invite only | Paper simulator, quotes, signals, charts and backtests | Historical Analytics and Strategy Lab |
| --- | --- | --- | --- |
| 1 | 0 | Paused for everyone | Paused for everyone |
| 1 | 1 | Paused even after acceptance | Paused even for invited Premium accounts |
| 0 | 1 | Verified account with an accepted, unrevoked invitation | Same invitation plus Premium access |
| 0 | 0 | Public, including guests | Premium accounts |

Both switches accept only `0` and `1`. A missing setting defaults to `0`. Never clear both switches to close access. The guest paper URL remains a sign-in destination. When access is restricted it shows instructions without loading the trading engine, browser portfolios or portfolio sync. Direct requests for restricted data are refused on the server before any price or history lookup.

Synthetic research, the waitlist, account creation, help and disclosures stay public. Neither joining the waitlist, creating an account, signing in to a portfolio nor having Premium access admits a tester. Invitations never grant a subscription. The server closes checkout while either switch is on. Keep `NORTH_STRIPE_TEST=0`. Owner-only features are independent.

## Manage invitations

Use a private terminal with the same approved account database, session secret and feature settings as the web process. The management commands have no public HTTP endpoint. They prompt for the email address with hidden input. Do not type an email on the command line or record the terminal. These commands never send mail.

```sh
python -m flask --app web beta issue --days 7
python -m flask --app web beta status
python -m flask --app web beta revoke
```

- **Issue** shows one code once. Give it privately to the invited mailbox only after invitation delivery is authorized. The deadline defaults to seven days and accepts 1–30 days. Issuing again replaces a pending or expired code. Revoke an active grant before reissuing.
- **Status** returns `missing`, `pending`, `expired`, `active` or `revoked`. An active grant survives the claim deadline. The sample-only pause always wins.
- **Revoke** cancels a pending code or removes accepted access on the next protected request, across sessions. An open tab may still display data it already received. Previously saved portfolios, exports, independent Supabase permissions and other account access are unaffected.
- **Storage** uses separate keyed hashes for the normalized address and random 120-bit code. A successful claim clears the code hash and binds the grant to the verified account. Rotating the session secret ends sessions and invalidates old invitations and grants. Reissue after verifying the recipient. Never restore an old secret or backup without reconciling revocations first.

## Accept on a phone

Open **Paper trading** and use **Sign in to North Signal** or **Create an account** with the invited address. Verify the mailbox using the account verification email. Under **Account → Free private beta**, paste the separate invitation code and tap **Accept invitation**. The page shows **Invitation accepted**. A linked portfolio session needs a North Signal password sign-in to accept a new invitation. A previously accepted grant works on a valid linked session for the same account.

If a code fails, check the signed-in address and ask the issuer to check status. The form limits attempts by address and client IP. Avoid sharing codes or entering them in URLs or feedback. The verification code and invitation code serve different purposes.

## Check account email before enabling invitations

Keep the sample pause on. Open **Sign in → Forgot your password?** and then **I already have a code**.
The first page should offer **Request recovery code** and the second **Change password**.
Both pages can be checked without sending mail. If the link is missing, open `/forgot-password`
and `/reset-password` directly. An HTTP 503 with “Account email is temporarily unavailable”
means the [web app's mail configuration check](../northsignal/auth.py) failed. Sign-in and
registration can still load when email is offline.

To verify this state before enabling invitations, open
[Live paper-flow check](https://github.com/frost9223/Coinbase-paper-agent/actions/workflows/live-smoke.yml).
Tap **Run workflow**, choose the revision to check, select **Expect sample-only mode** and leave
**Expect invitation-only mode** unchecked. Under **Account email before invitations**, choose
the expected state and tap **Run workflow**.

| Choice | Expected result |
| --- | --- |
| `auto` | Eight checks. Recovery stays untested while invitations are off. |
| `offline` | Nine checks. Sign-in and registration work, sign-in omits the recovery link, and each recovery URL returns the specific account email 503 notice. |
| `available` | Nine checks. All four forms have editable fields and enabled buttons, and the links to request and enter a code are visible. |

The equivalent command for the current pause is
`python tests/live_smoke.py "$SITE" --sample-only --account-email offline`.
The check rejects redirects and unrelated 503 pages. It never submits a form. Once invitations
are enabled, use the default `auto` with the invitation check. It always requires recovery forms.

Start with the [offline MailerSend rehearsal](mailersend-sandbox.md). It checks both codes and
session revocation without contacting a provider. A real Sandbox trial requires separate approval
and an isolated queue. Hosted delivery still needs its own test.

Before sending any hosted mail, obtain approval for the provider, sender, test mailbox,
worker and cost. The [account mail instructions](platform.md#account-email-and-migration)
describe the shared account database and signing key. The web app and worker must use the
same settings. Never copy credentials into logs or a support request.

For an approved trial, verify that a new disposable account receives its verification code
and can use it. Request a password reset in a second browser, redeem that code and check
that the first browser loses access. Record only the revision, time, delivery results and
session behavior privately. Leave invitations and checkout disabled throughout this trial.

## Prepare an approved release

1. Keep sample-only mode enabled. Confirm the environment points to the intended persistent account store and confirm [backup and recovery](phase-2d3-recovery.md), verification email delivery, worker operation, stable session signing and correct proxy settings. Never run hosted migrations as part of web startup.
2. Deploy the compatible code with invitations disabled before updating an existing private schema. Obtain separate approval for [migration 0004](../migrations/versions/0004_beta_invitations.py). The [private PostgreSQL checks](phase-2d-private-storage.md) accept the exact previous layout while invitations are disabled. Older code may refuse the new schema. The migration adds an empty table and does not enroll existing accounts or waitlist entries.
3. Confirm restricted grants and row-level security. Once authorized, set `NORTH_BETA_INVITE_ONLY=1` on all web processes while retaining `NORTH_SAMPLE_ONLY=1`. Verify the newly running revision. Use an approved test account for verification and redemption before any tester invitations. The switches do not start a mail worker.
4. Run `python tests/live_smoke.py "$SITE" --sample-only --invite-only` against the approved origin. The same two options appear in the manual guest workflow. Expect nine passes and one intentional skip. Hosted restricted checks block unexpected browser requests before dispatch and do not send active direct-market denial probes; those are tested against a disposable local fixture and remain unverified on the host without separate authorization. The guest check opens sign-in, registration and both recovery forms. It rejects redirects, offline pages and missing controls. It never submits a form, requests a code or creates an account. A passing result cannot establish that the worker runs or mail arrives. Before invitations are enabled, use `--sample-only` alone. Expect eight passes and the same intentional skip. The check requires the invitation panel to be absent and allows email to be offline.
5. Keep outside invitations and Coinbase data on hold until [market-data rights](step-4-commercial-readiness.md#market-data-and-outside-access) and the audience are approved. If a later release resumes paper trading, keep the invitation switch enabled and use `--invite-only` alone. Verify that an uninvited account still cannot access history, a tester can use the allowed features and revoking the grant stops new data in the same session.

To pause access, set sample-only mode on and verify it before changing any other switch. Keep the compatible release and schema in place. An earlier build can ignore the invitation switch or reject a migrated database.

## Local evidence

The [browser test](../tests/browser_smoke.py) exercises acceptance during the pause, then a paper trade using synthetic provider responses and revocation in the same browser. [Route checks](../tests/test_beta_invites.py), [service checks](../tests/test_invitation_service.py) and [storage checks](../tests/test_beta_storage.py) cover verified identity, access decisions, code expiry, concurrent claims, reissue, migration and failure behavior. Run them with the [isolated QA runner](../tests/run_local_qa.py). For manual local trials the CLI and web process need the same development-only signing secret. The standard localdev launcher intentionally generates a new secret for each process.
