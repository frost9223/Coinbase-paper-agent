# Step 4 · Commercial readiness

**Decision recorded.** The planned private beta will be free and invitation-only. No payment details or paid subscriptions will be required. Invitations remain on hold until market-data rights and access controls cover the intended audience. Sample-only mode is off by default. Enable it on each public web process while permission is pending.

## Roadmap evidence as of 2026-12-18

| Item | Evidence and scope |
| --- | --- |
| Step 3 paper flow | On December 15, [all 12 live checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/49949251490) passed on the deployed site, including a simulated buy and sell, a limit order, backup, reload and the feedback link. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/49949124275) also passed on `3bf3d69`. |
| Step 3 outside trials | On December 17, the owner confirmed that three different outside testers tried the paper flow and provided written feedback. A read-only aggregate check confirmed the records. The feedback stays private. |
| Step 4 restricted release | [Sample-only mode](https://github.com/frost9223/Coinbase-paper-agent/pull/30) and [invitation controls](https://github.com/frost9223/Coinbase-paper-agent/pull/31) are merged. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50001315807) passed on `680ee5f` with the separate recovery job skipped. The [eight guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50001508163) confirmed the pause, legal pages, waitlist form, synthetic reports and direct refusals. |
| Step 4 recovery and deployment | [PR #32](https://github.com/frost9223/Coinbase-paper-agent/pull/32) passed [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50099821476) and the [sample-only guest check](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50099830345). After merge, [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50100617419) and the separate [encrypted recovery rehearsal](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50100617139) passed on `28e2962`. All [eight post-deploy checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50100859165) passed with the simulator paused. |
| Step 4 account email | [PR #33](https://github.com/frost9223/Coinbase-paper-agent/pull/33) added checks for account recovery. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50128176222) and the separate [encrypted recovery rehearsal](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50128177081) passed on `008369c`. All [eight guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50128319003) passed after deployment. This mode permits email to be offline. Both recovery pages returned HTTP 503. [MailerSend preparation](mailersend-sandbox.md) uses simulated requests only. |
| Step 4 upgrade rehearsal | [PR #34](https://github.com/frost9223/Coinbase-paper-agent/pull/34) verified two encrypted restores and a failed migration followed by a successful retry. [Recovery](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50131556630) used synthetic data. [Guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50131690394) verified the pause on `a49e922`. |
| Step 4 email rehearsal | [PR #35](https://github.com/frost9223/Coinbase-paper-agent/pull/35) rehearsed verification and reset with two simulated requests. See the [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50131991805), [standalone recovery run](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50131992320) and [sample-only guest check](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50132136036) for `023c238`. Email remains offline pending separate approval. |
| Step 4 recovery page verification | [PR #36](https://github.com/frost9223/Coinbase-paper-agent/pull/36) deployed as `8d4072d`. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50133366151) and the [separate recovery workflow](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50133365468) passed. The [nine guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50133543577) verified the sample-only pause, working account forms and the intended offline notice on both recovery URLs. No code was requested. |
| Step 4 intake recovery | [PR #37](https://github.com/frost9223/Coinbase-paper-agent/pull/37) deployed as `164cb4a`. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50155217877) passed. The [recovery workflow](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50155217212) verified separate synthetic archives and two restores with waitlist and feedback protections. The [nine guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50165331210) verified the pause and offline email. Guest checks cannot establish the active [account database](phase-2d-private-storage.md#verify-the-account-database-without-submitting-a-form). |
| Step 4 storage verification | [PR #38](https://github.com/frost9223/Coinbase-paper-agent/pull/38) deployed as `96fd428`. The [nine guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192109831) passed. The [private log guide](phase-2d-private-storage.md#verify-the-account-database-without-submitting-a-form) explains the separate configuration and connection checks. |
| Step 4 account restore | [PR #39](https://github.com/frost9223/Coinbase-paper-agent/pull/39) deployed as `9e61ff3`. [Platform checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192313321) and all [nine guest checks](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192409283) passed with the simulator paused and email offline. The separate [PostgreSQL 17 rehearsal](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192312573) checked permissions and compared all six private application tables after restoring synthetic data. |

Step 3 is complete. Keep the simulator paused while written permission is outstanding.
Before opening the free beta, follow the [invitation release checklist](invitation-only-beta.md#prepare-an-approved-release),
including backup, account storage, verification mail and the separately approved migration.

### Local checks on the readiness branch

On December 17, Node 22 and 24 each passed 50 paper-engine tests. The [QA runner](../tests/run_local_qa.py)
passed 195 tests on SQLite with 32 PostgreSQL-only skips and all 227 on disposable PostgreSQL 16.
Loopback SMTP, the signed-in browser trade and the [guest check in four modes](../tests/live_smoke_local.py)
passed. The [encrypted PostgreSQL 17 restore](phase-2d3-recovery.md) preserved the active,
revoked and pending invitations. A separate local test deliberately admitted a revoked account
after restore and confirmed that the access check failed. These tests used synthetic accounts
and a local mailbox. Hosted delivery and recovery still require separate evidence.

## What the product offers in standard mode

| Area | Current behavior | Evidence |
| --- | --- | --- |
| Free | $0. Paper trading, historical backtests and sample comparisons in Strategy Lab. | [Plan cards](../templates/_plans.html) and [access checks](../northsignal/research.py) |
| Premium | $12.99 per month at the default setting. Historical Coinbase data in Analytics and Strategy Lab. Optional AI explanations use only synthetic samples. | [Pricing](../templates/pricing.html), [configuration](../northsignal/__init__.py) and [AI tests](../tests/test_ai_gates.py) |
| Onboarding | The home page explains the simulator. The first visit to Paper includes a guide. Users can join the waitlist from Home or Pricing. | [Home](../templates/home.html), [form handling](../northsignal/intake.py), [phone flow](../tests/browser_smoke.py) and [database access tests](../tests/test_supabase_intake_policies.py) |
| Disclosures | The paper-only notice links to the terms. The legal pages are drafts for review before sales. | [Notice](../templates/_disclaimer.html), [terms](../templates/terms.html), [privacy](../templates/privacy.html) and [page checks](../tests/test_intake.py) |

## Market data and outside access

The [Coinbase Market Data Terms](https://www.coinbase.com/legal/market_data) dated August 7, 2026 limit the standard license to personal or research use by the individual or the organization’s officers and employees. Sections 2–3 require express written consent for outside display or distribution, including derived charts and analytics. Check any separate agreement and its scope with counsel. A publicly callable API, an invitation list and a search-engine exclusion do not establish these rights.

**Review current access before sharing a link.** The [guest routes](../northsignal/access.py) include the paper page, price feeds and backtester. Opening the simulator can fetch prices without a sign-in. Keep access restricted to the permitted audience, including direct API requests. If permission is absent, use an approved access restriction or fully isolate a synthetic version before external testing. Merely opening the synthetic home demo leaves the other routes reachable.

| Surface | Uses to cover in writing |
| --- | --- |
| [Price feeds](../web.py) and [chart](../market.py) | Advanced Trade BTC-USD and ETH-USD candles, JSON, browser display, refreshes, alerts, moving averages and signals |
| [Paper portfolio](../static/paper.js) and [backtester](../backtest.py) | Simulated fills, position values and returns, cached candles, browser storage, optional cloud sync, CSV downloads and JSON backups |
| [Premium research](../northsignal/analytics.py) | Historical charts, risk metrics and strategy comparisons including buy and hold |
| [AI](../northsignal/ai.py) | Keep both the route and provider restricted to synthetic reports. Do not include Coinbase data or derived metrics in AI requests. |

### Sample-only mode while permission is pending

Run `NORTH_SAMPLE_ONLY=1 python localdev.py` to try the preview locally. Local development disables external form delivery. For an approved release, keep `NORTH_STRIPE_TEST=0`, apply `NORTH_SAMPLE_ONLY=1` to every web process and verify the new revision before opening access. The switch takes effect at startup.

- **Visitors** can use synthetic Analytics and Strategy Lab, read the disclosures and join a configured waitlist. The paper page supports sign-in callbacks without loading portfolios or the trading engine. Checkout is closed.
- **Direct requests** for quotes, signals, market snapshots, historical backtests including CSV and Coinbase research return HTTP 403 even for Premium accounts. [Route tests](../tests/test_sample_only.py) check that the server skips provider and cache lookups.
- **Existing data** stays in place. The switch cannot recall exports or data already in an open tab. It leaves Supabase permissions and owner-only live features unchanged. Recheck storage, exports and any other access paths against the license.
- **Verification** uses the [guest check](../tests/live_smoke.py) with `--sample-only`: eight hosted passes and one intentional skip of direct-market probes, which are checked against a disposable local fixture. A normal 12-step paper-flow run should fail in this mode. The [local browser test](../tests/browser_smoke.py) checks both modes and preservation of saved portfolios.
- **Rollback** requires care. An older build can ignore the setting. Keep the site restricted at the hosting layer if rolling back to a build without this protection. Removing the setting or using `0` restores public paper feeds unless [invitation controls](invitation-only-beta.md) are enabled. Verify those controls with both switches enabled before considering a change to market-data access.

### Review before enabling market data

Confirm in writing which APIs, products, time intervals and derived reports the agreement covers. Check tester limits, delays, attribution, retention and export rules. Keep correspondence, fees and agreement details private. Any later paid plan requires a fresh review of the permitted uses.

## Payment acceptance

[Billing](../northsignal/billing.py) supports Stripe test mode only. The [offline acceptance tests](../tests/test_billing_acceptance.py) use the installed Stripe SDK with simulated HTTP responses. They exercise the monthly price, checkout retry, signed events, access to both Premium workspaces, renewal, failed payments, recovery and cancellation. They do not demonstrate a transaction with Stripe.

**Free private beta.** Keep checkout disabled and retain the waitlist and free sample preview. Joining the waitlist does not grant beta access. The proposed Premium price stays unchanged. Any later sale requires a separate decision, an approved [Stripe sandbox](https://docs.stripe.com/testing) rehearsal and a production billing implementation with its own acceptance and deployment approval.

### Deferred until paid access is approved

Use an isolated staging origin, disposable accounts, test payment methods and an approved private account store. Use the [sandbox configuration](platform.md#subscription-and-ai-integrations) and keep secrets in the environment. Verify test mode before starting. Stop if any screen indicates a live charge.

1. Confirm the monthly USD price matches Pricing and the customer portal allows cancellation. Configure [signed events](https://docs.stripe.com/webhooks) for checkout completion and subscription creation, changes and deletion.
2. Verify a new account by email. A linked portfolio session should show a password sign-in link. With password sign-in, tap **Start test subscription**. Cancel checkout once and confirm access stays Free.
3. Complete checkout with a Stripe test method. Verify one customer and one subscription. A return to Account alone cannot grant access. The signed event must trigger a fresh subscription lookup. Check that Account shows Premium only for an eligible subscription with time remaining.
4. Replay the same event. Verify no duplicate entitlement. In [Billing simulations](https://docs.stripe.com/billing/testing), check renewal, a failed renewal and recovery. Past-due and unpaid states should lose paid access under the current policy.
5. Tap **Manage test subscription**. Schedule cancellation and check access through the paid period, then verify revocation when cancellation takes effect. Check that a second account stays Free throughout.

Save the date, build revision, test mode, event types, HTTP statuses and observed access changes privately. Exclude credentials, event bodies, personal data and provider identifiers from public reports. Before offering paid plans, review renewal, cancellation timing, refund and tax rules, the operator's contact information, and the privacy and retention disclosures.
