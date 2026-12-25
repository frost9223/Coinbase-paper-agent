# North Signal AI Analytics roadmap

**We’re preparing for a free, invitation-only beta.** Invitations
and checkout remain closed. You can [run the synthetic demo](README.md#run-the-development-version)
locally without an account or API keys. See [release notes](https://github.com/frost9223/Coinbase-paper-agent/releases)
for changes in each version.

## Available today

- **AI Analytics** shows how prices change over time. **Strategy Lab**
  compares three moving-average strategies with buying and holding on
  the same synthetic prices.
  [Learn how to read the results](docs/development.md#how-to-interpret-a-report).
- **Paper trading and backtesting** support BTC-USD and ETH-USD in
  [standard mode](docs/development.md#run-standard-mode). You can practice
  [limit orders, exits, and portfolio backups](docs/paper-trading.md).
  The hosted simulator remains paused while market data permissions are pending.

## In progress

Initial testing of the paper trading flow is complete. The remaining
[commercial readiness work](docs/step-4-commercial-readiness.md) includes
securing written permission to show market data to testers, verifying hosted
account storage and backups, and checking that verification and password
reset emails reach the intended inbox.

## Planned private beta

Once the [release checks](docs/invitation-only-beta.md#prepare-an-approved-release)
pass and the release is approved, invited testers would use verified accounts
to try the simulator. Joining the waitlist alone does not grant access.
The beta would require no payment details.

## Longer-term possibilities

A public release would depend on beta feedback and market data permissions
for a wider audience. Paid plans would require a separate decision, a review
of customer terms, and [billing tests](docs/step-4-commercial-readiness.md#payment-acceptance).

## Help improve the demo

Try comparing BTC-USD and ETH-USD in Strategy Lab. If a result is hard to
interpret, [report it](CONTRIBUTING.md#choose-where-to-start) with the
synthetic pair, time window, and metric that caused confusion.
