# ![North Signal AI Analytics — Paper trading for Bitcoin and Ethereum](docs/images/north-signal-banner.jpg)

[Run the demo](#run-the-development-version) · [Paper trading guide](docs/paper-trading.md) · [Roadmap](ROADMAP.md) · [Releases](https://github.com/frost9223/Coinbase-paper-agent/releases) · [Contribute](CONTRIBUTING.md)

**North Signal AI Analytics** lets you practice trading Bitcoin and Ethereum with simulated funds. Compare three moving-average strategies with buying and holding, then see how fees and price swings affect the results.

**Try it locally.** The demo uses a fixed set of synthetic prices. You can explore Analytics and Strategy Lab without signing in, connecting an exchange account, or supplying API keys. The planned private beta is free and invitation-only.

## Run the development version

You’ll need Git, Python 3.11 or newer, and SQLite 3.35 or newer. Start in a terminal.

```sh
git clone https://github.com/frost9223/Coinbase-paper-agent.git
cd Coinbase-paper-agent
```

**macOS or Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-render.txt
NORTH_SAMPLE_ONLY=1 python localdev.py
```

<details>
<summary>Windows PowerShell</summary>

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-render.txt
$env:NORTH_SAMPLE_ONLY = "1"
.\.venv\Scripts\python.exe localdev.py
```

The environment setting applies to this PowerShell session. After stopping the demo, open a fresh terminal in the repository folder before starting standard mode or running tests.

</details>

Open [AI Analytics](http://127.0.0.1:5000/analytics) in your browser. In GitHub Codespaces, open port 5000 from **Ports** and keep its visibility **Private**. Press **Ctrl+C** in the terminal to stop the server.

## Compare strategies on the same data

1. In **AI Analytics**, keep **Synthetic demo**, **BTC-USD**, and **120 minutes** selected. The price rose 2.43% over this window. How much of that change would a simulated portfolio capture?

   ![Synthetic BTC-USD report showing a 2.43% price rise over two hours and a maximum price drawdown of 1.54%.](docs/images/analytics-report.png)

2. Open [Strategy Lab](http://127.0.0.1:5000/strategy-lab) with the same settings. Each portfolio starts with $1,000. Each purchase uses $100 including the buy fee. The simulation charges 0.6% on each buy or sale.
3. Compare **End equity** and **Max drawdown**. Switch to **ETH-USD** or a different window and select **Compare strategies** to see whether the ranking changes.

![Strategy Lab results for the same synthetic window. Buy and hold finishes at $1,001.60, followed by the 5/20 moving-average strategy at $1,001.07.](docs/images/strategy-lab-report.png)

In this example, buying and holding finished **$0.53 ahead** of the 5/20 moving-average strategy. The benchmark invested just 10% of starting cash and paid a buy fee. Its 0.160% portfolio return measures something different from the price change on the chart.

## Explore the simulator

The commands above start **sample-only mode**. Paper orders, market feeds, and historical backtests are paused in this mode. AI explanations are optional and disabled by the local launcher.

| Goal | Where to start |
| --- | --- |
| Practice with $1,000 per pair, set exits, and export trades | [Paper trading and backtesting](docs/paper-trading.md) |
| Run standard mode with public Coinbase data or try a local account | [Development setup and page map](docs/development.md) |
| Run the terminal agent in paper mode | [Command-line guide](docs/agent.md#paper-trading) |
| Understand hosting, data permissions, and access controls | [Platform operations](docs/platform.md) |

The separate [owner tools](docs/agent.md#live-trading) can place real orders and are off by default. Leave them disabled for demos and development.

## Verification

After installing the dependencies above, run these checks from the repository root using the virtual environment and Node.js 22 or 24.

```sh
node --test tests/paper_regression.mjs
python -m unittest discover -s tests -v
```

On Windows, use `.\.venv\Scripts\python.exe` in place of `python` if the environment is inactive.

The [testing guide](docs/testing.md) covers browser checks, local email, and optional PostgreSQL setup. [Platform checks](.github/workflows/platform-tests.yml) run on pull requests and can also be started manually.

## Contribute

A clearer setup step, a reproducible bug report, or a test for a simulated trade makes a useful first contribution.

[Contribution guide](CONTRIBUTING.md) · [Open an issue](https://github.com/frost9223/Coinbase-paper-agent/issues/new/choose) · [Accessibility](ACCESSIBILITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Report a security concern](SECURITY.md)

## License and disclosures

Coinbase Paper Agent is the repository for North Signal AI Analytics, an independent project unaffiliated with Coinbase. The code uses the [PolyForm Noncommercial License 1.0.0](LICENSE). [Market data permissions](docs/platform.md#commercial-market-data-rights) are separate.

Simulated results do not predict future performance. This project is for education and research and provides no financial advice.
