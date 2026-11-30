"""Read-only live balances: off by default, password-gated, View-only keys only, no paper link."""

import ast
import base64
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from northsignal import live
from web import app

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "correct-horse-battery-staple"
LIVE_ENV = {
    live.KEY_NAME: "organizations/test/apiKeys/test",
    live.PRIVATE_KEY: "-----BEGIN EC PRIVATE KEY-----\\nnot-a-real-key\\n-----END EC PRIVATE KEY-----",
    live.VIEW_PASSWORD: PASSWORD,
}
PAPER_FILES = ["agent.py", "backtest.py", "market.py", "static/paper.js", "static/paper-account.js"]


def basic(password, user="owner"):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": "Basic " + token}


def fake_client(can_trade=False, can_transfer=False, pages=None, fail=False):
    client = MagicMock()
    if fail:
        client.get_api_key_permissions.side_effect = RuntimeError("401 key details here")
    client.get_api_key_permissions.return_value = {
        "can_view": True, "can_trade": can_trade, "can_transfer": can_transfer,
    }
    client.get_accounts.side_effect = pages or [{"accounts": [], "has_next": False}]
    return client


class LiveBalances(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def get(self, env, headers=None, coinbase=None):
        with patch.dict(os.environ, env, clear=False), \
                patch.object(live, "make_client", return_value=coinbase or fake_client()):
            return self.client.get("/live-balances", headers=headers or {})

    def test_off_without_settings(self):
        blank = {name: "" for name in LIVE_ENV}
        for missing in LIVE_ENV:
            env = {**LIVE_ENV, missing: ""}
            self.assertEqual(self.get(env, basic(PASSWORD)).status_code, 404, missing)
        self.assertEqual(self.get(blank).status_code, 404)

    def test_password_required(self):
        response = self.get(LIVE_ENV)
        self.assertEqual(response.status_code, 401)
        self.assertIn("Basic", response.headers["WWW-Authenticate"])
        self.assertEqual(self.get(LIVE_ENV, basic("wrong-password-123456")).status_code, 401)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_short_password_never_opens(self):
        env = {**LIVE_ENV, live.VIEW_PASSWORD: "short"}
        self.assertEqual(self.get(env, basic("short")).status_code, 401)

    def test_shows_nonzero_balances_across_pages(self):
        pages = [
            {"accounts": [
                {"currency": "USD", "name": "USD Wallet",
                 "available_balance": {"value": "12.50", "currency": "USD"},
                 "hold": {"value": "0", "currency": "USD"}},
                {"currency": "DOGE", "name": "DOGE Wallet",
                 "available_balance": {"value": "0", "currency": "DOGE"},
                 "hold": {"value": "0", "currency": "DOGE"}},
            ], "has_next": True, "cursor": "next"},
            {"accounts": [
                {"currency": "ETH", "name": "ETH Wallet",
                 "available_balance": {"value": "100.00000000", "currency": "ETH"},
                 "hold": {"value": "0.001", "currency": "ETH"}},
            ], "has_next": False},
        ]
        coinbase = fake_client(pages=pages)
        response = self.get(LIVE_ENV, basic(PASSWORD), coinbase)
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("12.5", body)
        self.assertIn("100<", body)  # plain digits, never 1E+2
        self.assertIn("0.001", body)
        self.assertNotIn("DOGE", body)
        self.assertLess(body.index(">ETH<"), body.index(">USD<"))
        self.assertEqual(coinbase.get_accounts.call_args_list[1].kwargs["cursor"], "next")

    def test_refuses_keys_that_can_trade_or_transfer(self):
        for flags in ({"can_trade": True}, {"can_transfer": True}):
            coinbase = fake_client(**flags)
            response = self.get(LIVE_ENV, basic(PASSWORD), coinbase)
            self.assertEqual(response.status_code, 403, flags)
            self.assertIn("View-only", response.get_data(as_text=True))
            coinbase.get_accounts.assert_not_called()

    def test_provider_errors_are_not_echoed(self):
        response = self.get(LIVE_ENV, basic(PASSWORD), fake_client(fail=True))
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("key details", response.get_data(as_text=True))

    def test_only_read_calls_are_made(self):
        coinbase = fake_client()
        self.get(LIVE_ENV, basic(PASSWORD), coinbase)
        called = {name for name, *_ in coinbase.method_calls}
        self.assertEqual(called, {"get_api_key_permissions", "get_accounts"})

    def test_escaped_newlines_in_private_key_are_restored(self):
        with patch.dict(os.environ, LIVE_ENV):
            self.assertIn("\n", live.private_key())
            self.assertNotIn("\\n", live.private_key())

    def test_no_order_or_transfer_calls_in_live_module(self):
        source = (ROOT / "northsignal" / "live.py").read_text()
        for word in ("order", "transfer(", "convert", "withdraw", "send("):
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(word.rstrip("("), node.attr.lower(), node.attr)

    def test_paper_and_live_stay_separate(self):
        live_imports = set()
        for node in ast.walk(ast.parse((ROOT / "northsignal" / "live.py").read_text())):
            if isinstance(node, ast.Import):
                live_imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                live_imports.add(node.module.split(".")[0])
        self.assertIn("flask", live_imports)
        self.assertTrue(live_imports.isdisjoint({"agent", "backtest", "market", "web"}))
        for name in PAPER_FILES:
            text = (ROOT / name).read_text()
            self.assertNotIn("COINBASE_LIVE_", text, name)
            self.assertNotIn("northsignal.live", text, name)


if __name__ == "__main__":
    unittest.main()
