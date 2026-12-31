"""Verify that a beta code grants only the invited account access, subject to the hold."""
import os
import unittest
from decimal import Decimal
from unittest.mock import patch

import sqlalchemy as sa
from flask import Flask

from northsignal import install, invitations
from northsignal.db import accounts
from test_platform import PlatformCase
from web import app


class BetaConfigTests(unittest.TestCase):
    def test_strict_opt_in_independent_of_sample_only(self):
        for raw, enabled in ((None, False), ("0", False), ("1", True)):
            env = {"NORTH_SAMPLE_ONLY": "1"}
            if raw is not None:
                env["NORTH_BETA_INVITE_ONLY"] = raw
            with self.subTest(raw=raw), patch.dict(os.environ, env, clear=True):
                probe = Flask(__name__)
                install(probe)
                self.addCleanup(probe.extensions["north_db"].dispose)
                self.assertIs(probe.config["BETA_INVITE_ONLY"], enabled)
                self.assertTrue(probe.config["SAMPLE_ONLY"])
        for raw in ("", "true", "off", "2"):
            with patch.dict(os.environ, {"NORTH_BETA_INVITE_ONLY": raw}, clear=True):
                with self.assertRaisesRegex(ValueError, "NORTH_BETA_INVITE_ONLY"):
                    install(Flask(__name__))


class BetaRoutes(PlatformCase):
    def setUp(self):
        super().setUp()
        app.config.update(BETA_INVITE_ONLY=True, SAMPLE_ONLY=False)
        for name in ("web.signal", "web.latest_quote", "market.public", "backtest.historical_prices",
                     "northsignal.analytics.historical_prices", "northsignal.ai.explain"):
            self.enterContext(patch(name, side_effect=AssertionError(f"Unexpected call to {name}")))

    def issue(self, email="qa@example.invalid"):
        with app.app_context():
            return invitations.issue(email)

    def accept(self, code):
        return self.c.post("/account/beta", data={"csrf": self.csrf("/account"), "code": code})

    def assert_locked(self, client=None, status=403):
        client = client or self.c
        page = client.get("/paper?code=fixture&invited=1")
        self.assertEqual(page.status_code, 200)
        for key in (b"/static/paper.js", b"backup-export", b"paper-check", b"start-here.js"):
            self.assertNotIn(key, page.data)
        for feed in ("market", "quote", "signal"):
            for product in ("BTC-USD", "ETH-USD"):
                path = f"/{feed}/{product}?invited=1"
                with self.subTest(path=path):
                    result = client.get(path)
                    self.assertEqual(result.status_code, status)
                    self.assertEqual(set(result.get_json()), {"error"})
                    self.assertTrue(result.cache_control.no_store)
                    self.assertEqual(client.head(path).status_code, status)
        for path in ("/backtest", "/backtest?run=1", "/analytics?source=coinbase",
                     "/strategy-lab?source=coinbase"):
            with self.subTest(path=path):
                result = client.get(path)
                self.assertEqual(result.status_code, status)
                self.assertTrue(result.cache_control.no_store)
                self.assertEqual(client.head(path).status_code, status)
        self.assertEqual(client.post("/backtest", data={"run": "1"}).status_code, status)

    def test_public_samples_and_waitlist_are_separate_from_beta(self):
        self.assert_locked()
        self.assertIn(b"Invitation required", self.c.get("/paper").data)
        self.assertEqual(self.c.post("/account/beta").status_code, 303)
        with patch("northsignal.intake.store", return_value="saved") as store:
            result = self.c.post("/waitlist", headers={"Origin": "http://localhost"},
                                 data={"email": "qa@example.invalid", "source": "home", "plan": "free"})
            self.assertEqual(result.status_code, 303)
            store.assert_called_once()
        with app.app_context():
            self.assertEqual(invitations.status("qa@example.invalid"), "missing")
        for path in ("/", "/pricing", "/analytics", "/strategy-lab", "/feedback", "/terms", "/privacy"):
            page = self.c.get(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertNotIn(b"/billing/checkout", page.data)
            self.assertNotIn(b'href="/backtest', page.data)
            self.assertNotIn(b'value="coinbase"', page.data)
            if path in ("/analytics", "/strategy-lab"):
                self.assertIn(b"Synthetic demo", page.data)
        self.assert_locked()

    def test_verification_csrf_and_invited_address_all_required(self):
        self.register()
        code = self.issue()
        self.assertEqual(self.accept(code).status_code, 403)
        self.assertNotIn(b"Invitation code", self.c.get("/account").data)
        self.verify_email()
        self.assertEqual(self.c.post("/account/beta", data={"code": code}).status_code, 400)
        self.assertEqual(self.c.get("/account/beta").status_code, 405)
        other = self.issue("other@example.invalid")
        response = self.accept(other)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(other.encode() not in response.data)
        self.assertNotIn(b"other@example.invalid", response.data)
        self.assert_locked()
        success = self.accept(code)
        self.assertEqual(success.status_code, 303)
        self.assertEqual(success.location, "/account#private-beta")
        self.assertTrue(code not in str(success.headers))
        self.assertEqual(self.accept(code).status_code, 400)
        with self.c.session_transaction() as cookie:
            self.assertFalse(any("beta" in k or "invite" in k for k in cookie))
        self.assertIn(b"Invitation accepted", self.c.get("/account").data)

    def test_free_invitee_still_obeys_hold_and_premium_rules(self):
        self.register()
        self.verify_email()
        api = self.sandbox()
        with patch.dict(app.config, SAMPLE_ONLY=True):
            self.assertEqual(self.accept(self.issue()).status_code, 303)
            self.assertIn(b"Paper trading is paused", self.c.get("/paper").data)
            self.assertIn(b"Invitation accepted", self.c.get("/account").data)
            self.assert_locked()
        account = self.c.get("/account").data
        self.assertIn(b"<dd>Free</dd>", account)
        self.assertIn(b'Open paper trading', account)
        self.assertIn(b'paper-check', self.c.get("/paper").data)
        self.assertEqual(self.c.get("/backtest").status_code, 200)
        with patch("web.latest_quote", return_value=Decimal("100")) as quote:
            self.assertEqual(self.c.get("/quote/BTC-USD").status_code, 200)
            quote.assert_called_once()
        for path in ("/analytics", "/strategy-lab"):
            self.assertIn(b"Premium research", self.c.get(path + "?source=coinbase").data)
        self.assertEqual(self.c.post("/analytics/explain").status_code, 403)
        self.assertEqual(self.c.post("/billing/checkout", data={"csrf": self.csrf("/account")}).status_code, 503)
        self.assertFalse(api.mock_calls)
        self.assertNotIn(b"/billing/checkout", self.c.get("/pricing").data)

    def test_premium_cannot_skip_invitation_and_revocation_overrides_all_sessions(self):
        self.preview()
        self.verify_email()
        self.assert_locked()
        self.assertEqual(self.c.post("/analytics/explain", data={
            "source": "coinbase", "csrf": self.csrf("/account")
        }).status_code, 403)
        self.assertEqual(self.accept(self.issue()).status_code, 303)
        second = app.test_client()
        second.set_cookie("north_session", self.c.get_cookie("north_session").value)
        self.assertIn(b"paper-check", second.get("/paper").data)
        with patch("northsignal.analytics.snapshot", side_effect=ValueError) as report:
            self.assertEqual(self.c.get("/analytics?source=coinbase").status_code, 503)
            report.assert_called_once()
        with patch.dict(app.config, SAMPLE_ONLY=True):
            self.assert_locked()
        with app.app_context():
            self.assertTrue(invitations.revoke("qa@example.invalid"))
        self.assert_locked(self.c)
        self.assert_locked(second)
        self.assertIn(b"<dd>Premium</dd>", self.c.get("/account").data)
        self.assertNotIn(b"source=coinbase", self.c.get("/account").data)

    def test_active_invitation_does_not_authorize_stale_account_sessions(self):
        # Seed a fictional verified account and accepted invitation directly in
        # the disposable fixture; no sign-in, email or provider is involved.
        account = {"id": "fixture-invited", "email": "invited@example.invalid", "verified_at": 1}
        with self.db.begin() as conn:
            conn.execute(accounts.insert().values(**account, password_hash="unused"))
        with app.app_context():
            self.assertTrue(invitations.redeem(account, invitations.issue(account["email"])))

        with self.c.session_transaction() as cookie:
            cookie["account_id"] = account["id"]
            cookie["session_version"] = 0
        second = app.test_client()
        second.set_cookie("north_session", self.c.get_cookie("north_session").value)
        for client in (self.c, second):
            self.assertIn(b"paper-check", client.get("/paper").data)

        # Model the session-version change made by password recovery.
        # The invitation stays active, but neither old browser may use it.
        with self.db.begin() as conn:
            conn.execute(accounts.update().where(accounts.c.id == account["id"]).values(session_version=1))
        with patch("northsignal.invitations.admitted", side_effect=AssertionError(
                "A stale session must not reach invitation authorization")) as check:
            for client in (self.c, second):
                self.assert_locked(client)
                self.assertEqual(client.get("/account").status_code, 302)
                with client.session_transaction() as cookie:
                    self.assertNotIn("account_id", cookie)
                    self.assertNotIn("session_version", cookie)
            check.assert_not_called()

        # A fresh fixture session is still entitled to the existing invitation.
        # Password recovery should not accidentally revoke beta membership.
        with app.app_context():
            self.assertEqual(invitations.status(account["email"]), "active")
        fresh = app.test_client()
        with fresh.session_transaction() as cookie:
            cookie["account_id"] = account["id"]
            cookie["session_version"] = 1
        self.assertIn(b"paper-check", fresh.get("/paper").data)
        with patch.dict(app.config, SAMPLE_ONLY=True):
            self.assert_locked(fresh)

    def test_claim_rate_limit_and_session_invalidation(self):
        self.register()
        self.verify_email()
        code = self.issue()
        for _ in range(10):
            self.assertEqual(self.accept("wrong").status_code, 400)
        self.assertEqual(self.accept(code).status_code, 429)
        with app.app_context():
            self.assertEqual(invitations.status("qa@example.invalid"), "pending")
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(session_version=1))
        self.assert_locked()
        self.assertEqual(self.c.get("/account").status_code, 302)

    def test_disabled_access_and_unavailable_storage_fail_closed(self):
        self.register()
        self.verify_email()
        with patch.dict(app.config, BETA_INVITE_ONLY=False), patch("northsignal.invitations.admitted") as check:
            self.assertEqual(self.c.post("/account/beta").status_code, 404)
            self.assertNotIn(b"Invitation code", self.c.get("/account").data)
            self.assertIn(b"paper-check", self.c.get("/paper").data)
            check.assert_not_called()
        with patch("northsignal.invitations.admitted", side_effect=sa.exc.SQLAlchemyError("fixture")):
            self.assert_locked(status=503)
            self.assertEqual(self.accept("test").status_code, 503)
            self.assertIn(b"Synthetic demo", self.c.get("/analytics").data)
        with patch.dict(app.config, SECRET_KEY=None):
            self.assert_locked()
