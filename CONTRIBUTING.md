# Contributing to Coinbase Paper Agent

Thanks for helping improve the paper trading simulator and North Signal AI Analytics.
First-time contributors are welcome. You can clarify a setup step, tell us
which chart was hard to read, or add a test for a simulated trade.

Please follow our [Code of Conduct](CODE_OF_CONDUCT.md). Be specific about the
change you want to see and give other contributors room to ask questions.

## Choose where to start

[Search existing issues](https://github.com/frost9223/Coinbase-paper-agent/issues)
to see whether someone is already working on the problem. If you find a match,
add any new details there. Otherwise, choose the option that fits your task.

- [Report a bug](https://github.com/frost9223/Coinbase-paper-agent/issues/new?template=01-bug.yml).
  Include the page or command, steps to reproduce, expected result, and actual result.
  For trades, include the pair, time in UTC, and relevant settings.
- [Suggest a feature](https://github.com/frost9223/Coinbase-paper-agent/issues/new?template=02-feature.yml).
  Explain who would benefit and what they could do after the change.
  Discuss larger changes in an issue before you start coding.
- [Improve the docs](https://github.com/frost9223/Coinbase-paper-agent/issues/new?template=03-docs.yml).
  Link to the page and tell us which step was hard to follow.
- [Report an accessibility barrier](ACCESSIBILITY.md#report-a-barrier).
  Describe the task you wanted to complete and where you got stuck.

### Example bug report

> I set a BTC-USD limit order to expire at 14:00 UTC. The 14:00 candle met
> the limit. I expected the order to expire, but the simulator filled it.

## Work safely

- Use synthetic data, disposable local accounts, and simulated funds. Never place
  real orders or move money to test a change.
- Keep passwords, API keys, database URLs, local mail, portfolio backups, and
  private tester feedback out of commits, screenshots, logs, and public posts.
- If you find a security problem, follow the [security policy](SECURITY.md)
  and [report it privately](https://github.com/frost9223/Coinbase-paper-agent/security/advisories/new).

## Send a pull request

1. Fork the repository and create a branch from `main`.
2. For a documentation change, use GitHub's **Preview** tab and check the links.
   For code changes, follow the [local setup guide](README.md#run-the-development-version).
3. Keep the change focused. Update the docs when behavior changes. For bug fixes,
   add a test that reproduces the problem when possible.
4. Run the [checks that apply](README.md#verification) and record the results.
   For the paper engine, run `node --test tests/paper_regression.mjs`.
   For Python changes, run `python -m unittest discover -s tests -v`.
5. Open a draft pull request against `main`. Use the
   [pull request template](.github/PULL_REQUEST_TEMPLATE.md) to explain the change,
   link related issues, and note any checks you couldn't run. For visual changes,
   include a screenshot with sample data.
