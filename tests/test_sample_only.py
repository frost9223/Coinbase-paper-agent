"""Temporary market-data hold. Fail on any feed or cached history lookup."""

import json
import os
import re
import unittest
from decimal import Decimal
from unittest.mock import patch

from flask import Flask

from northsignal import analytics, install
from test_platform import PlatformCase
from northsignal.db import accounts
from werkzeug.security import generate_password_hash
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

    def test_sample_report_matrix_selects_the_requested_pair_and_window_without_providers(self):
        """All advertised preview choices must render the full synthetic window."""
        # Visitors should not need an account database or real data provider.
        app.config["SECRET_KEY"] = None
        with (
            patch("agent.urlopen", side_effect=AssertionError("Unexpected market request")),
            patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected HTTP request")),
            patch("northsignal.analytics.current_end", side_effect=AssertionError("Unexpected market clock")),
        ):
            for invite_only in (False, True):
                with patch.dict(app.config, BETA_INVITE_ONLY=invite_only):
                    for product in ("BTC-USD", "ETH-USD"):
                        for count in (60, 120, 240):
                            with self.subTest(invite_only=invite_only, product=product, count=count):
                                # Reference the underlying fixture, not snapshot() or compare().
                                end = 1735732800
                                rows = analytics.sample_candles(product)[-count:]
                                self.assertEqual([row[0] for row in rows], list(range(end - 60 * count, end, 60)))
                                query = {"source": "sample", "product": product, "window": str(count)}
                                metrics = self.c.get("/analytics", query_string=query)
                                lab = self.c.get("/strategy-lab", query_string=query)
                                for page in (metrics, lab):
                                    self.assertEqual(page.status_code, 200)
                                    self.assertIn(f"{product} report".encode(), page.data)
                                    self.assertIn(f"{count}/{count} candles".encode(), page.data)
                                    self.assertIn(b"Synthetic demo", page.data)
                                    self.assertNotIn(b'value="coinbase"', page.data)
                                    self.assertNotIn(b'href="/backtest', page.data)

                                # Compare all chart timestamps and values, not merely count.
                                points = re.search(rb'<script type="application/json">(.*?)</script>', metrics.data)
                                self.assertIsNotNone(points)
                                self.assertEqual(json.loads(points.group(1)),
                                                 [[t, float(close)] for t, _, close in rows])

                                # Independent benchmark arithmetic: $100 including a
                                # 0.6% entry fee, $900 uninvested, marked at last close.
                                units = Decimal("100") / (rows[0][1] * Decimal("1.006"))
                                equity = Decimal("900") + units * rows[-1][2]
                                self.assertIn(
                                    f'<th scope="row">Buy and hold</th><td>${equity:,.2f}</td>'.encode(),
                                    lab.data,
                                )

    def test_invalid_sample_choices_do_not_fall_back_to_a_report(self):
        for invalid in ({"source": "invalid"}, {"product": "UNKNOWN"}, {"window": "61"}):
            with self.subTest(invalid=invalid):
                query = {"source": "sample", "product": "ETH-USD", "window": "60", **invalid}
                with patch("northsignal.analytics.snapshot") as snapshot:
                    for path in ("/analytics", "/strategy-lab"):
                        self.assertEqual(self.c.get(path, query_string=query).status_code, 400)
                    snapshot.assert_not_called()

    def test_existing_password_sign_in_remains_available_during_mail_outage(self):
        """A mail outage disables recovery, not existing password sessions."""
        # Seed only disposable synthetic data; no registration, email, or provider call.
        fixtures = (
            ("unverified-fixture@example.invalid", "unverified", None),
            ("verified-fixture@example.invalid", "verified", 1735732800),
        )
        password = "a fictional test passphrase"
        with self.db.begin() as conn:
            for email, account_id, verified_at in fixtures:
                conn.execute(accounts.insert().values(
                    id=account_id, email=email, password_hash=generate_password_hash(password),
                    verified_at=verified_at,
                ))

        for config in (
            {"MAIL_MODE": "off"},
            {"MAIL_MODE": "mailersend", "MAIL_FROM": "fixture@example.invalid", "MAILERSEND_API_TOKEN": ""},
        ):
            for email, account_id, verified_at in fixtures:
                with (
                    self.subTest(config=config["MAIL_MODE"], account=account_id),
                    patch.dict(app.config, config),
                    patch("northsignal.account_mail.queue",
                          side_effect=AssertionError("Unexpected outgoing mail")) as queue,
                    patch("requests.sessions.Session.request",
                          side_effect=AssertionError("Unexpected provider HTTP request")),
                ):
                    # Use a fresh browser-equivalent session for every combination.
                    self.c = app.test_client()
                    login = self.c.get("/login")
                    self.assertEqual(login.status_code, 200)
                    self.assertNotIn(b'href="/forgot-password"', login.data)
                    self.assertIn(b"<h1>Sign in</h1>", login.data)
                    self.assertEqual(self.c.get("/account").status_code, 302)
                    csrf = self.csrf("/login")
                    rejected = self.c.post("/login", data={
                        "email": email, "password": "incorrect-fixture", "csrf": csrf,
                    })
                    self.assertEqual(rejected.status_code, 401)
                    self.assertEqual(self.c.get("/account").status_code, 302)
                    accepted = self.c.post("/login", data={
                        "email": email, "password": password, "csrf": csrf,
                    })
                    self.assertEqual(accepted.status_code, 303)
                    self.assertTrue(accepted.headers["Location"].endswith("/account"))
                    page = self.c.get("/account")
                    self.assertEqual(page.status_code, 200)
                    self.assertIn(email.encode(), page.data)
                    if verified_at is None:
                        self.assertIn(b"Email verification is offline.", page.data)
                    else:
                        self.assertIn(b"Email verified.", page.data)
                    with self.c.session_transaction() as session:
                        self.assertEqual(session["account_id"], account_id)
                    for path in ("/forgot-password", "/reset-password"):
                        recovery = self.c.get(path)
                        self.assertEqual(recovery.status_code, 503)
                        self.assertIn(b"Account email is temporarily unavailable.", recovery.data)
                    with self.db.connect() as conn:
                        record = conn.execute(accounts.select().where(
                            accounts.c.id == account_id)).mappings().one()
                        self.assertEqual(record["verified_at"], verified_at)
                    queue.assert_not_called()

    def test_stale_recovery_forms_fail_closed_when_email_goes_offline(self):
        # Load the recovery form while the fixture is configured. No code is
        # requested; only a guest CSRF token is obtained from the local page.
        csrf = self.csrf("/forgot-password")
        data = {"csrf": csrf, "email": "stale-form@example.invalid",
                "code": "FIXTUREONLY", "password": "fictional-form-value"}

        # The service can go offline after a visitor has opened the form.
        # A valid token must not let a stale submission enqueue or redeem a
        # code, consume a rate limit or reach the account database.
        for config in (
            {"MAIL_MODE": "off"},
            {"MAIL_MODE": "mailersend", "MAIL_FROM": "fixture@example.invalid", "MAILERSEND_API_TOKEN": ""},
        ):
            with (
                self.subTest(config=config),
                patch.dict(app.config, config),
                patch("northsignal.auth.allow_code_attempt",
                      side_effect=AssertionError("Unexpected recovery quota lookup")) as quota,
                patch("northsignal.auth.engine",
                      side_effect=AssertionError("Unexpected account storage lookup")) as storage,
                patch("northsignal.account_mail.queue",
                      side_effect=AssertionError("Unexpected recovery code queue")) as queue,
                patch("northsignal.account_mail.redeem",
                      side_effect=AssertionError("Unexpected recovery code redemption")) as redeem,
            ):
                for path in ("/forgot-password", "/reset-password"):
                    offline = self.c.get(path)
                    self.assertEqual(offline.status_code, 503)
                    for state, token in (("valid", csrf), ("expired", "expired"), ("missing", "")):
                        with self.subTest(path=path, csrf_state=state):
                            response = self.c.post(path, data={**data, "csrf": token})
                            self.assertEqual(response.status_code, 503)
                            self.assertTrue(response.cache_control.no_store)
                            self.assertEqual(response.data, offline.data)
                            self.assertIn(b"Account email is temporarily unavailable.", response.data)
                            for value in ("email", "code", "password"):
                                self.assertNotIn(data[value].encode(), response.data)
                quota.assert_not_called()
                storage.assert_not_called()
                queue.assert_not_called()
                redeem.assert_not_called()

    def test_waitlist_and_verified_sign_in_never_enable_checkout(self):
        self.register()
        self.verify_email()
        api = self.sandbox()
        for path in ("/", "/pricing", "/?waitlist=joined"):
            self.assertNotIn(b"/billing/checkout", self.c.get(path).data)
        res = self.c.post("/billing/checkout", data={"csrf": self.csrf("/account")})
        self.assertEqual(res.status_code, 503)
        self.assertFalse(api.mock_calls)
