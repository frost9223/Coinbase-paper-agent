Contributing to Coinbase Paper Agent
Thanks for helping improve the paper trading simulator and North Signal AI Analytics! First-time contributors are welcome. You can start by clarifying a setup step, reporting a confusing chart, or adding a test for a simulated trade.

Please follow our Code of Conduct. Keep feedback specific, respectful, and focused on the work.

Report a bug or suggest a feature
Search existing issues before opening a new one.

Bugs — Include the page or command, steps to reproduce, expected result, and actual result. For a trading issue, include the pair, candle time in UTC, and relevant settings. Use made-up balances and remove personal details.
Ideas — Describe the problem, who it affects, and how your proposed change would help. Discuss large changes in an issue before starting work.
For example, a useful bug report might say “I set a BTC-USD paper limit order to expire at 14:00 UTC. The 14:00 candle met the limit. I expected the order to expire, but the simulator filled it.”

Work safely
Keep trades simulated. Never place real orders or use real funds to test a change.
Use synthetic data and disposable local accounts. Keep API keys, passwords, database URLs, local mail, portfolio backups, and private tester feedback out of commits, issues, logs, and screenshots.
Report security concerns privately to the maintainer. If GitHub offers Security → Report a vulnerability, use that option. Keep sensitive details out of public issues and pull requests.
Submit a pull request
Fork the repository and create a branch from main.
Follow the local setup instructions. Documentation edits can be previewed directly in GitHub.
Keep the change focused. Update the documentation if behavior changes. For a bug fix, add a test that reproduces the problem when possible.
Run the relevant checks. For example, run node --test tests/paper_regression.mjs for the paper engine or python -m unittest discover -s tests -v for Python changes.
Open a pull request against main. Explain what changed and why, link any related issue, and list the checks you ran, their results, and anything you couldn't verify. For visual changes, include a screenshot with sample data.
