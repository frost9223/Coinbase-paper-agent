"""Exercise the live smoke check with synthetic prices and a feedback topic regression.

Run it where Playwright is installed: python tests/live_smoke_local.py
The live check itself needs no stub; this only keeps it from rotting unseen.
"""

import os
import secrets
import sys
import tempfile
from pathlib import Path
from threading import Thread
from urllib.error import URLError
from unittest.mock import patch

from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

MINUTE = 60


def synthetic_prices(path, **params):
    """Stand in for Coinbase's candle endpoint with a gently moving price."""
    start, end = int(params["start"]), int(params["end"])
    rows = []
    for stamp in range(start // MINUTE * MINUTE, end, MINUTE):
        price = 100 + (stamp // MINUTE) % 5
        rows.append(
            dict(start=stamp, open=str(price), close=str(price), high=str(price + 1),
                 low=str(price - 1), volume="1")
        )
    return {"candles": rows}


def prices_down(path, **params):
    raise URLError("synthetic outage")


def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/live-smoke.sqlite3",
            NORTH_SESSION_SECRET=secrets.token_urlsafe(40),
            NORTH_LOCAL_HTTP="1",
            NORTH_STRIPE_TEST="0",
            NORTH_AI_ENABLED="0",
            NORTH_MAIL_MODE="local",
            SUPABASE_URL="",
            SUPABASE_PUBLISHABLE_KEY="",
        )
        import agent
        import backtest
        import live_smoke
        import market
        import web
        from northsignal import intake
        from northsignal.db import migrate

        migrate(web.app.extensions["north_db"])
        executable = os.environ.get("BROWSER_EXECUTABLE")
        server, origin = serve(web.app)
        try:
            outcomes = {}
            topics = intake.TOPIC_KEYS
            for label, fake, feedback_topics in (
                ("prices work", synthetic_prices, topics),
                ("prices down", prices_down, topics),
                ("wrong feedback topic", synthetic_prices, topics - {"paper"}),
            ):
                for module in (agent, backtest, market, web):
                    module.public = fake
                with patch.object(intake, "TOPIC_KEYS", feedback_topics):
                    report = live_smoke.run(origin, 20, executable, None)
                print(report.text(origin))
                outcomes[label] = [row[:2] for row in report.rows]
        finally:
            server.shutdown()
    good = outcomes["prices work"]
    assert good and all(result == "PASS" for _, result in good), "the check failed on a healthy site"
    assert len(good) == 12, f"expected 12 steps, saw {len(good)}"
    for label, expected_step in (
        ("prices down", "Paper check reads the live price and draws the chart"),
        ("wrong feedback topic", "Paper trading guide opens the tester feedback form"),
    ):
        failed = [name for name, result in outcomes[label] if result == "FAIL"]
        assert failed == [expected_step], (label, failed)
    print("\nThe live check passes on a healthy site and catches price outages and incorrect feedback topics.")


if __name__ == "__main__":
    main()
