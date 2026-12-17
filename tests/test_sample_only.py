"""Temporary market-data hold. Fail on any feed or cached history lookup."""

import os
import unittest
from unittest.mock import patch

from flask import Flask

from northsignal import install
from test_platform import PlatformCase
from web import app


class SampleOnlyConfigTests(unittest.TestCase):
    def test_only_explicit_zero_or_unset_preserves_normal_service(self):
        for value, expected in ((None, False), ("0", False), ("1", True)):
            env = {} if value is None else {"NORTH_SAMPLE_ONLY": value}
            with self.subTest(value=value), patch.dict(os.environ, env, clear=True):
                probe = Flask(__name__)
                install(probe)
                self.addCleanup(probe.extensions["north_db"].dispose)
                self.assertIs(probe.config["SAMPLE_ONLY"], expected)
        for bad in ("", "true", "off", "2"):
            with self.subTest(bad=bad), patch.dict(os.environ, NORTH_SAMPLE_ONLY=bad):
                with self.assertRaisesRegex(ValueError, "NORTH_SAMPLE_ONLY"):
                    install(Flask(__name__))


class SampleOnlyTests(PlatformCase):
    def setUp(self):
        super().setUp()
        app.config["SAMPLE_ONLY"] = True
        for name in ("web.signal", "web.latest_quote", "market.public", "backtest.historical_prices",
                     "northsignal.analytics.historical_prices", "northsignal.ai.explain"):
            self.enterContext(patch(name, side_effect=AssertionError(f"Unexpected call to {name}")))

    def check_market_hold(self):
        for product in ("BTC-USD", "ETH-USD"):
            for route in ("market", "quote", "signal"):
                path = f"/{route}/{product}?source=sample"
                with self.subTest(path=path):
                    res = self.c.get(path)
                    self.assertEqual(res.status_code, 403)
                    self.assertEqual(set(res.get_json()), {"error"})
                    self.assertTrue(res.cache_control.no_store)
                    self.assertEqual(self.c.head(path).status_code, 403)
        for path in ("/backtest", "/backtest?run=1&product=ETH-USD", "/analytics?source=coinbase",
                     "/strategy-lab?source=coinbase&premium=1"):
            with self.subTest(path=path):
                res = self.c.get(path)
                self.assertEqual(res.status_code, 403)
                self.assertIn(b"Open sample analytics", res.data)
                self.assertTrue(res.cache_control.no_store)
                self.assertEqual(self.c.head(path).status_code, 403)
        self.assertEqual(self.c.post("/backtest", data={"window": "120"}).status_code, 403)

    def test_guests_and_premium_cannot_use_market_data(self):
        self.check_market_hold()
        self.preview()
        self.check_market_hold()
        self.assertEqual(self.c.post("/analytics/explain", data={
            "source": "coinbase", "csrf": self.csrf("/account")
        }).status_code, 403)
        self.assertIn(b"<dd>Premium</dd>", self.c.get("/account").data)
        self.assertNotIn(b"source=coinbase", self.c.get("/account").data)

    def test_paper_keeps_account_callbacks_without_loading_the_simulator(self):
        with patch.dict(os.environ, SUPABASE_URL="https://paper.invalid",
                        SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture"):
            res = self.c.get("/paper?code=fixture")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Paper trading is paused", res.data)
        self.assertIn(b'id="paper-account"', res.data)
        self.assertIn(b"paper-sign-in.js", res.data)
        for marker in (b"/static/paper.js", b"start-here.js", b"backup-export", b"paper-check",
                       b'id="price-chart"', b"data-pair-summary"):
            self.assertNotIn(marker, res.data)

    def test_sample_research_and_waitlist_work_without_account_storage(self):
        app.config["SECRET_KEY"] = None
        for path, status in (("/login", 503), ("/missing-page", 404), ("/feedback?sent=1", 200)):
            with self.subTest(path=path):
                res = self.c.get(path)
                self.assertEqual(res.status_code, status)
                self.assertIn(b"Open sample analytics", res.data)
                self.assertNotIn(b"Paper trading and the sample", res.data)
        self.assertIn(b"How the sample works", self.c.get("/").data)
        for path in ("/", "/pricing", "/analytics", "/strategy-lab", "/paper",
                     "/terms", "/privacy", "/feedback"):
            with self.subTest(path=path):
                res = self.c.get(path)
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"Paper trading only", res.data)
                self.assertNotIn(b"source=coinbase", res.data)
                self.assertNotIn(b'href="/backtest', res.data)
                if path in ("/", "/pricing"):
                    self.assertIn(b'action="/waitlist"', res.data)
                    self.assertIn(b"invitation", res.data)
                if path in ("/analytics", "/strategy-lab"):
                    self.assertIn(b"Synthetic demo", res.data)
                    self.assertNotIn(b'value="coinbase"', res.data)
        with patch("northsignal.intake.store", return_value="saved") as store:
            res = self.c.post("/waitlist", headers={"Origin": "http://localhost"},
                              data={"email": "sample@example.invalid", "source": "home", "plan": "free"})
            self.assertEqual(res.status_code, 303)
            store.assert_called_once_with("waitlist", {
                "email": "sample@example.invalid", "source": "home", "plan": "free",
            })

    def test_waitlist_and_verified_sign_in_never_enable_checkout(self):
        self.register()
        self.verify_email()
        api = self.sandbox()
        for path in ("/", "/pricing", "/?waitlist=joined"):
            self.assertNotIn(b"/billing/checkout", self.c.get(path).data)
        res = self.c.post("/billing/checkout", data={"csrf": self.csrf("/account")})
        self.assertEqual(res.status_code, 503)
        self.assertFalse(api.mock_calls)
