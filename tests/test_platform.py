"""Offline regression checks. The default database is a disposable SQLite file."""

import base64
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
import sqlalchemy as sa
import stripe
from werkzeug.security import check_password_hash

from backtest import simulate
from northsignal import account_mail, analytics
from northsignal.identity import MAX_SESSION_SECONDS, SESSION_SECONDS
from northsignal.db import account_mail as jobs
from northsignal.db import accounts, events, identity_links, migrate, reserve
from web import app


class PlatformCase(unittest.TestCase):
    start_revision = "head"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        config = patch.dict(
            app.config,
            TESTING=True,
            MAIL_MODE="local",
            MAIL_DIRECTORY=Path(self.tmp.name) / "mailbox",
            SECRET_KEY="test-session-key" * 3,
            SESSION_COOKIE_SECURE=False,
            BILLING_TEST_ENABLED=False,
            AI_ENABLED=False,
            IDENTITY_BRIDGE=False,
            IDENTITY_APPLE=False,
            IDENTITY_URL="",
            IDENTITY_KEY="",
            OPENAI_KEY="",
            OPENAI_MODEL="",
        )
        env = patch.dict(os.environ, SUPABASE_URL="", SUPABASE_PUBLISHABLE_KEY="")
        env.start()
        self.addCleanup(env.stop)
        config.start()
        self.addCleanup(config.stop)
        pg = os.environ.get("NORTH_TEST_PG_URL")
        if pg:
            url = sa.engine.make_url(pg)
            self.assertIn(url.host, ("localhost", "127.0.0.1"))
            schema = "north_test_" + uuid.uuid4().hex
            admin = sa.create_engine(url)
            with admin.begin() as conn:
                conn.execute(sa.schema.CreateSchema(schema))

            def remove_schema():
                with admin.begin() as conn:
                    conn.execute(sa.schema.DropSchema(schema, cascade=True))
                admin.dispose()

            self.addCleanup(remove_schema)
            self.db = sa.create_engine(url, connect_args={"options": "-c search_path=" + schema})
        else:
            self.db = sa.create_engine(f"sqlite:///{Path(self.tmp.name) / 'qa.sqlite3'}")
        self.addCleanup(self.db.dispose)
        migrate(self.db, self.start_revision)
        ext = patch.dict(app.extensions, north_db=self.db)
        ext.start()
        self.addCleanup(ext.stop)
        self.c = app.test_client()

    def csrf(self, path):
        page = self.c.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()

    def register(self):
        email = "QA@Example.invalid"
        res = self.c.post(
            "/register",
            data=dict(email=email, password="a local test passphrase", csrf=self.csrf("/register")),
        )
        self.assertEqual(res.status_code, 303)
        with self.db.connect() as conn:
            return conn.execute(sa.select(accounts)).mappings().one()

    def preview(self):
        account = self.register()
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(preview_until=int(time.time()) + 600))
        return account

    def mail_code(self, subject):
        path = app.config["MAIL_DIRECTORY"]
        with app.app_context():
            account_mail.deliver_batch()
        for item in sorted(path.glob("*.eml"), key=lambda f: f.stat().st_mtime_ns, reverse=True):
            content = item.read_text()
            if subject in content:
                return re.search(r"code is ([A-Z2-7-]+)", content).group(1)
        self.fail("Missing local fixture message")

    def verify_email(self):
        code = self.mail_code("Subject: Verify")
        res = self.c.post("/account/email/verify", data={"csrf": self.csrf("/account"), "code": code})
        self.assertEqual(res.status_code, 303)

    def configure_sandbox(self):
        app.config.update(
            BILLING_TEST_ENABLED=True,
            STRIPE_KEY="sk_test_fixture",
            STRIPE_SIGNING_SECRET="whsec_fixture",
            STRIPE_PRICE="price_fixture",
            PUBLIC_ORIGIN="http://localhost:5000",
            STRIPE_PREVIOUS_PRICES=(),
        )

    def sandbox(self):
        self.configure_sandbox()
        api = MagicMock()
        mock = patch("northsignal.billing.service", return_value=api)
        mock.start()
        self.addCleanup(mock.stop)
        return api

    def send_event(self, event_id, kind="customer.subscription.updated", live=False, valid=True):
        stamp = int(time.time())
        payload = json.dumps(
            {
                "id": event_id,
                "object": "event",
                "type": kind,
                "livemode": live,
                "created": stamp,
                "data": {"object": {"customer": "cus_qa"}},
            }
        ).encode()
        digest = hmac.new(
            b"whsec_fixture", str(stamp).encode() + b"." + payload, hashlib.sha256
        ).hexdigest()
        return self.c.post(
            "/billing/webhook",
            data=payload,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={stamp},v1={digest if valid else 'invalid'}"},
        )


class PlatformTests(PlatformCase):
    def test_public_pages_and_legacy_entry_points(self):
        for path in ("/", "/pricing", "/analytics", "/strategy-lab", "/paper", "/backtest", "/health"):
            self.assertEqual(self.c.get(path).status_code, 200, path)
        self.assertIn(b"backup-export", self.c.get("/paper").data)
        self.assertIn(b'href="/paper"', self.c.get("/backtest").data)
        for path in ("/market/FAKE", "/signal/FAKE", "/quote/FAKE"):
            self.assertEqual(self.c.get(path).status_code, 400)
        for path in ("/order", "/live", "/trade"):
            self.assertEqual(self.c.post(path).status_code, 404)

    def test_browser_icons_are_public_images_that_never_touch_the_session(self):
        import struct

        ico = self.c.get("/favicon.ico")
        self.assertEqual(ico.status_code, 200)
        self.assertIn(ico.mimetype, ("image/x-icon", "image/vnd.microsoft.icon"))
        self.assertEqual(ico.data[:4], b"\x00\x00\x01\x00")
        logo = self.c.get("/static/north-signal.svg")
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(logo.mimetype, "image/svg+xml")
        self.assertIn(b"<svg", logo.data)
        responses = [ico, logo]
        for path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            icon = self.c.get(path)
            self.assertEqual(icon.status_code, 200, path)
            self.assertEqual(icon.mimetype, "image/png", path)
            self.assertEqual(icon.data[:8], b"\x89PNG\r\n\x1a\n", path)
            self.assertEqual(struct.unpack(">II", icon.data[16:24]), (180, 180), path)
            responses.append(icon)
        for response in responses:
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn("Cookie", response.headers.get("Vary", ""))
            response.close()

    def test_schema_is_repeatable(self):
        migrate(self.db)
        self.assertEqual(
            set(sa.inspect(self.db).get_table_names()),
            {"alembic_version", "accounts", "billing_events", "usage_windows", "account_mail",
             "identity_links", "beta_invitations"},
        )

    def test_accounts_disabled_without_key(self):
        app.config["SECRET_KEY"] = None
        self.assertEqual(self.c.get("/register").status_code, 503)
        self.assertEqual(self.c.get("/paper").status_code, 200)

    def test_authentication_csrf_and_session_rotation(self):
        fields = dict(email="qa@example.invalid", password="a local test passphrase")
        self.assertEqual(self.c.post("/register", data=fields).status_code, 400)
        previous = self.csrf("/register")
        a = self.register()
        self.assertEqual(a["email"], fields["email"])
        self.assertTrue(check_password_hash(a["password_hash"], fields["password"]))
        self.assertEqual(self.c.post("/logout", data={"csrf": previous}).status_code, 400)
        cookie = self.c.get_cookie("north_session")
        self.assertTrue(cookie.http_only)
        self.assertEqual(cookie.same_site, "Lax")
        token = self.csrf("/account")
        self.assertEqual(self.c.post("/logout", data={"csrf": token}).status_code, 303)
        self.assertEqual(self.c.get("/account").status_code, 302)
        token = self.csrf("/login")
        self.assertEqual(
            self.c.post("/login", data={**fields, "password": "wrong", "csrf": token}).status_code, 401
        )
        self.assertEqual(self.c.post("/login", data={**fields, "csrf": token}).status_code, 303)

    def test_auth_retry_email_is_escaped_and_request_only(self):
        token = self.csrf("/login")
        for path in ("/login", "/register"):
            fields = dict(email="Sam&Lee@example.invalid", password="Q4t-short", csrf=token)
            res = self.c.post(path, data=fields)
            self.assertEqual(res.status_code, 401 if path == "/login" else 400)
            self.assertIn(b'value="Sam&amp;Lee@example.invalid"', res.data)
            self.assertNotIn(fields["password"].encode(), res.data)
            self.assertIn("no-store", res.headers["Cache-Control"])
            self.assertNotIn(b"Sam&amp;Lee", self.c.get(path).data)
            # An oversized address must not turn into a different address on retry.
            fields["email"] = "x" * 254 + "@example.invalid"
            res = self.c.post(path, data=fields)
            self.assertEqual(res.status_code, 400)
            self.assertNotIn(b"x" * 254, res.data)

    def test_registration_validation_and_duplicate(self):
        self.register()
        token = self.csrf("/account")
        for email, password, status in (
            ("bad", "long enough password", 400),
            ("test@example.invalid", "short", 400),
            ("qa@example.invalid", "long enough password", 409),
        ):
            res = self.c.post("/register", data=dict(email=email, password=password, csrf=token))
            self.assertEqual(res.status_code, status)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(accounts)), 1)

    def test_concurrent_quota_reservations(self):
        def attempt(_):
            with app.app_context():
                return reserve("test", 4, 600)

        with ThreadPoolExecutor(max_workers=8) as workers:
            self.assertEqual(sum(workers.map(attempt, range(16))), 4)

    def test_source_and_server_side_entitlements(self):
        with patch("northsignal.analytics.historical_prices") as fetch:
            for path in ("/analytics", "/strategy-lab"):
                self.assertEqual(self.c.get(path + "?source=coinbase&premium=1").status_code, 403)
            self.assertEqual(self.c.post("/analytics/explain").status_code, 403)
            self.register()
            self.assertEqual(self.c.get("/analytics?source=coinbase").status_code, 403)
            fetch.assert_not_called()
        self.assertEqual(self.c.get("/analytics?source=unknown").status_code, 400)
        self.assertEqual(self.c.get("/strategy-lab?window=5").status_code, 400)
        self.assertEqual(self.c.get("/analytics?product=SOL-USD").status_code, 400)

    def test_historical_data_errors_are_explicit(self):
        self.preview()
        with patch("northsignal.analytics.historical_prices", side_effect=OSError):
            res = self.c.get("/analytics?source=coinbase")
            self.assertEqual(res.status_code, 503)
            self.assertIn(b"Retry", res.data)
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(preview_until=1))
        self.assertEqual(self.c.get("/analytics?source=coinbase").status_code, 403)

    def test_quant_metrics_and_missing_observations(self):
        bars = ((0, 100, 100), (60, 100, 120), (180, 120, 90), (240, 90, 99))
        data = tuple((t, Decimal(o), Decimal(c)) for t, o, c in bars)
        with patch("northsignal.analytics.historical_prices", return_value=data):
            r = analytics.snapshot("coinbase", "BTC-USD", 60, 3600)
        self.assertEqual(r["available"], 4)
        self.assertEqual(r["change"], -1)
        self.assertEqual(r["drawdown"], 25)
        self.assertAlmostEqual(r["volatility"], 7.071067812)
        with patch("northsignal.analytics.historical_prices", return_value=data[:1]):
            with self.assertRaises(ValueError):
                analytics.snapshot("coinbase", "BTC-USD", 60, 3600)

    def test_lab_matches_existing_engine_and_backtest_form(self):
        report = analytics.snapshot("sample", "BTC-USD", 120, analytics.SAMPLE_END)
        rows = analytics.compare(report)
        for row, (fast, slow) in zip(rows, analytics.PERIODS):
            ref = simulate(report["bars"], report["start"], budget=Decimal("100"), fast=fast, slow=slow)
            self.assertEqual((row["equity"], row["drawdown"]), (ref["equity"], ref["drawdown"]))
        self.assertEqual(rows[-1]["equity"], ref["hold_equity"])
        with (
            patch("backtest.time.time", return_value=analytics.SAMPLE_END + 60),
            patch("backtest.historical_prices", return_value=report["bars"]),
        ):
            response = self.c.post("/backtest", data={"window": "120", "budget": "100"})
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Download fills CSV", response.data)

    def test_disabled_and_wrong_mode_billing(self):
        for path in ("/billing/checkout", "/billing/webhook", "/billing/portal"):
            self.assertEqual(self.c.post(path).status_code, 503)
        api = self.sandbox()
        app.config["STRIPE_KEY"] = "sk_live_fixture"
        self.assertEqual(self.c.post("/billing/checkout").status_code, 503)
        api.customers.create.assert_not_called()

    def test_checkout_validation_reuse_and_ownership(self):
        self.register()
        self.verify_email()
        api = self.sandbox()
        token = self.csrf("/account")
        api.prices.retrieve.return_value = {
            "id": "price_fixture",
            "active": True,
            "livemode": False,
            "currency": "usd",
            "unit_amount": 100,
            "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
        }
        self.assertEqual(self.c.post("/billing/checkout", data={"csrf": token}).status_code, 503)
        api.checkout.sessions.create.assert_not_called()
        api.prices.retrieve.return_value["unit_amount"] = 1299
        api.customers.create.return_value = {"id": "cus_qa"}
        checkout = {"id": "cs_test_qa", "url": "https://checkout.stripe.com/test", "status": "open"}
        api.checkout.sessions.create.return_value = checkout
        api.checkout.sessions.retrieve.return_value = {
            **checkout,
            "line_items": {"data": [{"price": {"id": "price_fixture"}}]},
        }
        api.subscriptions.list.return_value.auto_paging_iter.return_value = []
        for _ in range(2):
            res = self.c.post(
                "/billing/checkout",
                data={"csrf": token, "customer": "cus_unrelated", "price": "ignored"},
            )
            self.assertEqual(res.status_code, 303)
        self.assertEqual(api.checkout.sessions.create.call_count, 1)
        self.assertEqual(api.checkout.sessions.create.call_args.args[0]["customer"], "cus_qa")
        self.assertEqual(self.c.get("/analytics?source=coinbase").status_code, 403)
        api.billing_portal.sessions.create.return_value = {"url": "https://billing.stripe.com/test"}
        self.assertEqual(
            self.c.post("/billing/portal", data={"csrf": token, "customer": "wrong"}).status_code, 303
        )
        self.assertEqual(api.billing_portal.sessions.create.call_args.args[0]["customer"], "cus_qa")

    def test_signed_events_retries_order_and_revocation(self):
        self.register()
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(stripe_customer="cus_qa"))
        api = self.sandbox()
        self.assertEqual(self.send_event("evt_bad", valid=False).status_code, 400)
        self.assertEqual(self.send_event("evt_live", live=True).status_code, 400)
        until = int(time.time()) + 3600
        sub = {
            "status": "active",
            "customer": "cus_qa",
            "livemode": False,
            "items": {"data": [{"price": {"id": "price_fixture"}, "current_period_end": until}]},
        }
        api.subscriptions.list.return_value.auto_paging_iter.return_value = [sub]
        self.assertEqual(self.send_event("evt_new").status_code, 204)
        self.assertEqual(self.send_event("evt_new").status_code, 204)
        self.assertEqual(api.subscriptions.list.call_count, 1)
        self.assertIn(b"Premium", self.c.get("/account").data)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(accounts.c.premium_until)), until)
        sub["status"] = "canceled"
        for event_id in ("evt_cancel", "evt_older"):
            self.assertEqual(self.send_event(event_id).status_code, 204)
        self.assertEqual(self.c.get("/analytics?source=coinbase").status_code, 403)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(events)), 3)

    def test_webhook_retry_recovers_after_provider_failure(self):
        self.register()
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(stripe_customer="cus_qa"))
        api = self.sandbox()
        api.subscriptions.list.side_effect = stripe.APIConnectionError("offline")
        self.assertEqual(self.send_event("evt_retry").status_code, 503)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(events)), 0)
        api.subscriptions.list.side_effect = None
        api.subscriptions.list.return_value.auto_paging_iter.return_value = []
        self.assertEqual(self.send_event("evt_retry").status_code, 204)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(events)), 1)

    def test_price_change_preserves_existing_subscription_and_replaces_old_checkout(self):
        self.register()
        self.verify_email()
        with self.db.begin() as conn:
            conn.execute(
                accounts.update().values(stripe_customer="cus_qa", checkout_session="cs_test_old")
            )
        api = self.sandbox()
        app.config["STRIPE_PREVIOUS_PRICES"] = ("price_previous",)
        api.prices.retrieve.return_value = {
            "id": "price_fixture",
            "active": True,
            "livemode": False,
            "currency": "usd",
            "unit_amount": 1299,
            "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
        }
        token = self.csrf("/account")
        until = int(time.time()) + 3600
        api.subscriptions.list.return_value.auto_paging_iter.return_value = [
            {
                "livemode": False,
                "customer": "cus_qa",
                "status": "active",
                "items": {"data": [{"price": {"id": "price_previous"}, "current_period_end": until}]},
            }
        ]
        res = self.c.post("/billing/checkout", data={"csrf": token})
        self.assertEqual(res.location, "/account")
        api.checkout.sessions.create.assert_not_called()
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(accounts.c.premium_until)), until)
        api.subscriptions.list.return_value.auto_paging_iter.return_value = []
        api.checkout.sessions.retrieve.return_value = {
            "status": "open",
            "line_items": {"data": [{"price": {"id": "price_previous"}}]},
        }
        api.checkout.sessions.create.return_value = {
            "id": "cs_test_new",
            "url": "https://checkout.stripe.com/test",
        }
        self.assertEqual(self.c.post("/billing/checkout", data={"csrf": token}).status_code, 303)
        api.checkout.sessions.expire.assert_called_once_with("cs_test_old")
        self.assertEqual(
            api.checkout.sessions.create.call_args.args[0]["line_items"],
            [{"price": "price_fixture", "quantity": 1}],
        )

    def test_ai_request_is_opt_in_limited_and_falls_back(self):
        self.preview()
        token = self.csrf("/account")
        data = dict(csrf=token, source="sample", end=analytics.SAMPLE_END)
        with patch("northsignal.ai.requests.post") as provider:
            self.assertEqual(self.c.post("/analytics/explain", data=data).status_code, 503)
            provider.assert_not_called()
            app.config.update(AI_ENABLED=True, OPENAI_MODEL="test-model", OPENAI_KEY="fixture-key")
            self.assertEqual(
                self.c.post("/analytics/explain", data={**data, "csrf": "wrong"}).status_code, 400
            )
            self.assertEqual(
                self.c.post("/analytics/explain", data={**data, "end": 1}).status_code, 400
            )
            provider.return_value.json.return_value = {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": "These are synthetic observations."}
                        ],
                    }
                ],
            }
            r = self.c.post("/analytics/explain", data=data)
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"These are synthetic observations.", r.data)
            payload = provider.call_args.kwargs["json"]
            self.assertFalse(payload["store"])
            self.assertNotIn("example.invalid", payload["input"])
            provider.side_effect = requests.Timeout()
            for _ in range(4):
                res = self.c.post("/analytics/explain", data=data)
                self.assertEqual(res.status_code, 503)
                self.assertIn(b"Reading this window", res.data)
            self.assertEqual(self.c.post("/analytics/explain", data=data).status_code, 429)
            self.assertEqual(provider.call_count, 5)

    def test_verification_checkout_and_delivery(self):
        self.register()
        api = self.sandbox()
        token = self.csrf("/account")
        self.assertEqual(self.c.post("/billing/checkout", data={"csrf": token}).status_code, 403)
        api.prices.retrieve.assert_not_called()
        code = self.mail_code("Subject: Verify")
        with self.db.connect() as conn:
            job = conn.execute(sa.select(jobs)).mappings().one()
            self.assertTrue(job["sent"])
            self.assertNotIn(code.replace("-", ""), str(job))
        self.assertNotIn(code.encode(), self.c.get("/account").data)
        self.assertEqual(self.c.post("/account/email/verify", data={"code": code}).status_code, 400)
        self.verify_email()
        self.assertIn(b"Email verified.", self.c.get("/account").data)
        with self.db.connect() as conn:
            self.assertIsNotNone(conn.scalar(sa.select(accounts.c.verified_at)))
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(jobs)), 0)

    def test_recovery_rotates_sessions_and_rejects_code_reuse(self):
        self.register()
        old_cookie = self.c.get_cookie("north_session").value
        email = "qa@example.invalid"
        token = self.csrf("/forgot-password")
        self.assertEqual(
            self.c.post("/forgot-password", data={"email": email, "csrf": token}).status_code, 200
        )
        code = self.mail_code("Subject: Reset")
        self.assertEqual(
            self.c.post("/account/email/verify", data={"code": code, "csrf": token}).status_code, 400
        )
        data = dict(csrf=token, email=email, code=code, password="new test passphrase")
        self.assertEqual(
            self.c.post("/reset-password", data={**data, "password": "short"}).status_code, 400
        )
        self.assertEqual(self.c.post("/reset-password", data=data).status_code, 200)
        other = app.test_client()
        other.set_cookie("north_session", old_cookie)
        self.assertEqual(other.get("/account").status_code, 302)
        self.assertEqual(self.c.get("/account").status_code, 302)
        data["csrf"] = self.csrf("/reset-password")
        self.assertEqual(self.c.post("/reset-password", data=data).status_code, 400)
        data["csrf"] = self.csrf("/login")
        self.assertEqual(
            self.c.post("/login", data={**data, "password": "a local test passphrase"}).status_code, 401
        )
        self.assertEqual(self.c.post("/login", data=data).status_code, 303)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(accounts.c.session_version)), 1)
            self.assertTrue(conn.scalar(sa.select(accounts.c.verified_at)))
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(jobs)), 0)

    def test_recovery_privacy_expiry_and_request_throttle(self):
        self.register()
        token = self.csrf("/forgot-password")

        def ask(email):
            return self.c.post("/forgot-password", data={"email": email, "csrf": token})

        oversized = ask("x" * 254 + "@example.invalid")
        self.assertEqual(oversized.status_code, 200)
        self.assertIn(b"If an account matches", oversized.data)
        self.assertNotIn(b"x" * 254, oversized.data)

        for email in ["missing@example.invalid"] + ["qa@example.invalid"] * 8:
            result = ask(email)
            self.assertEqual(result.status_code, 200)
            self.assertIn(b"If an account matches", result.data)
        with self.db.begin() as conn:
            scope = jobs.c.purpose == "reset"
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(jobs).where(scope)), 3)
        code = self.mail_code("Subject: Reset")
        with self.db.begin() as conn:
            conn.execute(jobs.update().where(scope).values(expires_at=1))
        self.assertEqual(
            self.c.post(
                "/reset-password",
                data=dict(
                    email="qa@example.invalid", code=code, csrf=token, password="never applied password"
                ),
            ).status_code,
            400,
        )

    def test_concurrent_recovery_accepts_one_redemption(self):
        self.register()
        self.c.post(
            "/forgot-password",
            data={"email": "qa@example.invalid", "csrf": self.csrf("/forgot-password")},
        )
        code = self.mail_code("Subject: Reset")

        def attempt(_):
            with app.app_context():
                return account_mail.redeem(
                    "qa@example.invalid",
                    "reset",
                    code,
                    {"session_version": accounts.c.session_version + 1},
                )

        with ThreadPoolExecutor(max_workers=3) as workers:
            self.assertEqual(sum(workers.map(attempt, range(3))), 1)

    def test_mail_worker_retries_without_replacing_code(self):
        self.register()
        with app.app_context(), patch("northsignal.account_mail.deliver_message", side_effect=OSError):
            self.assertEqual(account_mail.deliver_batch(), 0)
        with self.db.begin() as conn:
            job = conn.execute(sa.select(jobs)).mappings().one()
            self.assertFalse(job["sent"])
            self.assertGreater(job["available_at"], time.time())
            conn.execute(jobs.update().values(available_at=0))
        with app.app_context():
            expected = account_mail.code_for(job)
        self.assertEqual(self.mail_code("Subject: Verify").replace("-", ""), expected)
        with app.app_context():
            self.assertEqual(account_mail.deliver_batch(), 0)

    def test_ai_rejects_coinbase_data_before_fetch_or_provider_call(self):
        self.preview()
        app.config.update(AI_ENABLED=True, OPENAI_MODEL="test", OPENAI_KEY="fixture")
        with (
            patch("northsignal.research.analytics.snapshot") as snapshot,
            patch("northsignal.ai.requests.post") as provider,
        ):
            res = self.c.post(
                "/analytics/explain", data={"source": "coinbase", "csrf": self.csrf("/account")}
            )
            self.assertEqual(res.status_code, 403)
            snapshot.assert_not_called()
            provider.assert_not_called()

    def test_code_is_bound_to_account_and_resend_keeps_earlier_code_valid(self):
        self.register()
        first = self.mail_code("Subject: Verify")
        token = self.csrf("/account")
        self.assertEqual(self.c.post("/account/email/resend", data={"csrf": token}).status_code, 200)
        second = self.mail_code("Subject: Verify")
        self.assertNotEqual(first, second)
        other = app.test_client()
        res = other.get("/register")
        csrf = re.search(rb'name="csrf" value="([^"]+)"', res.data).group(1).decode()
        self.assertEqual(
            other.post(
                "/register",
                data={
                    "email": "other@example.invalid",
                    "password": "a second test phrase",
                    "csrf": csrf,
                },
            ).status_code,
            303,
        )
        csrf = re.search(rb'name="csrf" value="([^"]+)"', other.get("/account").data).group(1).decode()
        self.assertEqual(
            other.post("/account/email/verify", data={"code": first, "csrf": csrf}).status_code, 400
        )
        self.assertEqual(
            self.c.post("/account/email/verify", data={"code": first, "csrf": token}).status_code, 303
        )
        with self.db.connect() as conn:
            self.assertIsNone(
                conn.scalar(
                    sa.select(accounts.c.verified_at).where(accounts.c.email == "other@example.invalid")
                )
            )
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(jobs)), 1)

    def test_mail_worker_claims_each_message_once_across_workers(self):
        self.register()

        def drain(_):
            with app.app_context():
                return account_mail.deliver_batch()

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(sum(workers.map(drain, range(4))), 1)
        self.assertEqual(len(list(app.config["MAIL_DIRECTORY"].glob("*.eml"))), 1)


    def test_mailersend_requires_explicit_configuration(self):
        with app.app_context(), patch.dict(
            app.config, MAIL_MODE="mailersend", MAIL_FROM="sender@example.invalid",
            MAILERSEND_API_TOKEN="",
        ), patch("northsignal.account_mail.requests.post") as post:
            self.assertFalse(account_mail.configured())
            with self.assertRaises(ValueError):
                account_mail.deliver_batch()
            app.config["MAILERSEND_API_TOKEN"] = "mock-token"
            self.assertTrue(account_mail.configured())
            app.config["MAIL_FROM"] = "invalid"
            self.assertFalse(account_mail.configured())
            app.config["MAIL_FROM"] = "sender@example.invalid"
            app.config["SECRET_KEY"] = None
            self.assertFalse(account_mail.configured())
            post.assert_not_called()

    def test_mailersend_queues_verification_and_recovery_via_api(self):
        self.register()
        with app.app_context(), patch.dict(
            app.config, MAIL_MODE="mailersend", MAIL_FROM="sender@example.invalid",
            MAILERSEND_API_TOKEN="mock-token",
        ), patch("northsignal.account_mail.requests.post") as post, patch(
            "northsignal.account_mail.smtplib.SMTP"
        ) as smtp:
            post.return_value.status_code = 202
            post.return_value.headers = {"x-message-id": "mock-message-id"}
            with self.db.connect() as conn:
                job = conn.execute(sa.select(jobs)).mappings().one()
            expected = account_mail.code_for(job)
            self.assertEqual(account_mail.deliver_batch(), 1)
            url = post.call_args.args[0]
            kw = post.call_args.kwargs
            self.assertEqual(url, "https://api.mailersend.com/v1/email")
            self.assertEqual(kw["headers"]["Authorization"], "Bearer mock-token")
            self.assertFalse(kw["allow_redirects"])
            self.assertEqual(kw["timeout"], (5, 10))
            self.assertEqual(kw["json"]["from"]["email"], "sender@example.invalid")
            self.assertEqual(kw["json"]["to"], [{"email": "qa@example.invalid"}])
            self.assertEqual(kw["json"]["subject"], "Verify your North Signal email")
            code = re.search(r"code is ([A-Z2-7-]+)", kw["json"]["text"]).group(1)
            self.assertEqual(code.replace("-", ""), expected)
            with self.db.connect() as conn:
                self.assertTrue(conn.scalar(sa.select(jobs.c.sent)))
            self.assertEqual(account_mail.deliver_batch(), 0)
            post.assert_called_once()
            # Recovery uses the same transport and a different purpose/code.
            with self.db.begin() as conn:
                account_mail.queue(conn, "qa@example.invalid", "reset")
            self.assertEqual(account_mail.deliver_batch(), 1)
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["subject"], "Reset your North Signal password")
            self.assertIn("20 minutes", payload["text"])
            reset_code = re.search(r"code is ([A-Z2-7-]+)", payload["text"]).group(1)
            self.assertNotEqual(reset_code, code)
            smtp.assert_not_called()

    def test_mailersend_rejections_and_timeout_retry_same_code(self):
        self.register()
        with app.app_context(), patch.dict(
            app.config, MAIL_MODE="mailersend", MAIL_FROM="sender@example.invalid",
            MAILERSEND_API_TOKEN="mock-token",
        ), patch("northsignal.account_mail.requests.post") as post:
            original_text = None
            for status in (301, 401, 422, 429, 500, 202, None):
                with self.subTest(status=status):
                    post.side_effect = requests.Timeout("mock sensitive detail") if status is None else None
                    post.return_value.status_code = status
                    post.return_value.headers = {}  # Includes 202 with all recipients suppressed.
                    with self.assertLogs(app.logger, level="WARNING") as captured:
                        self.assertEqual(account_mail.deliver_batch(), 0)
                    self.assertNotIn("mock-token", str(captured.output))
                    self.assertNotIn("qa@example.invalid", str(captured.output))
                    self.assertNotIn("mock sensitive detail", str(captured.output))
                    body = post.call_args.kwargs["json"]["text"]
                    if original_text is None:
                        original_text = body
                    self.assertEqual(body, original_text)
                    with self.db.begin() as conn:
                        job = conn.execute(sa.select(jobs)).mappings().one()
                        self.assertFalse(job["sent"])
                        self.assertGreater(job["available_at"], time.time())
                        conn.execute(jobs.update().values(available_at=0))
            post.side_effect = None
            post.return_value.status_code = 202
            post.return_value.headers = {"x-message-id": "mock-id", "x-send-paused": "true"}
            self.assertEqual(account_mail.deliver_batch(), 1)
            self.assertEqual(post.call_args.kwargs["json"]["text"], original_text)
            self.assertEqual(account_mail.deliver_batch(), 0)


class IdentityTests(PlatformCase):
    origin = "https://abcdefghijklmnopqrst.supabase.co"
    password = "a local test passphrase"

    def setUp(self):
        super().setUp()
        app.config.update(IDENTITY_BRIDGE=True, IDENTITY_URL=self.origin, IDENTITY_KEY="sb_publishable_fixture")
        self.subject = str(uuid.uuid4())
        self.user = {
            "id": self.subject, "email": "qa@example.invalid", "role": "authenticated",
            "is_anonymous": False, "email_confirmed_at": "2026-01-01T00:00:00Z",
            "user_metadata": {"premium": True, "role": "admin"},
        }
        self.provider = patch("northsignal.identity.requests.get")
        self.get = self.provider.start()
        self.addCleanup(self.provider.stop)
        self.get.return_value.status_code = 200
        self.get.return_value.json.side_effect = lambda: self.user

    def token(self, **overrides):
        claims = dict(iss=self.origin + "/auth/v1", sub=self.subject, aud="authenticated",
                      role="authenticated", exp=int(time.time()) + 120)
        claims.update(overrides)
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        # Deliberately unsigned fixture; the mock stands in for Auth server verification.
        return "fixture." + payload + ".fixture"

    def exchange(self, action, token=None, csrf=True, password=None):
        data = {"csrf": self.csrf("/login")} if csrf else {}
        if password is not None:
            data["password"] = password
        return self.c.post(
            "/account/identity/" + action,
            data=data, headers={"Authorization": "Bearer " + (token or self.token())},
        )

    def count_links(self):
        with self.db.connect() as conn:
            return conn.scalar(sa.select(sa.func.count()).select_from(identity_links))

    def local_verified(self):
        account = self.register()
        self.verify_email()
        return account

    def logout_local(self):
        self.assertEqual(self.c.post("/logout", data={"csrf": self.csrf("/account")}).status_code, 303)

    def test_bridge_off_and_csrf_fail_before_provider(self):
        app.config["IDENTITY_BRIDGE"] = False
        self.assertEqual(self.exchange("sign-in").status_code, 404)
        app.config["IDENTITY_BRIDGE"] = True
        self.assertEqual(self.exchange("sign-in", csrf=False).status_code, 400)
        self.get.assert_not_called()

    def test_paper_identity_and_apple_controls_are_opt_in(self):
        with patch.dict(os.environ, SUPABASE_URL=self.origin, SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture"):
            app.config["IDENTITY_BRIDGE"] = False
            self.assertNotIn(b'id="paper-identity-bridge"', self.c.get("/paper").data)
            app.config["IDENTITY_BRIDGE"] = True
            app.config["IDENTITY_APPLE"] = False
            self.assertIn(b'id="paper-identity-bridge"', self.c.get("/paper").data)
            self.assertNotIn(b'id="paper-apple"', self.c.get("/paper").data)
            app.config["IDENTITY_APPLE"] = True
            self.assertIn(b'id="paper-apple"', self.c.get("/paper").data)
        self.get.assert_not_called()

    def test_invalid_tokens_and_identity_service_fail_closed(self):
        for changes in (
            {"iss": "https://wrong.example/auth/v1"},
            {"sub": str(uuid.uuid4())}, {"aud": "anon"}, {"role": "service_role"},
            {"exp": int(time.time()) - 1},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.exchange("sign-in", self.token(**changes)).status_code, 401)
        self.user["is_anonymous"] = True
        self.assertEqual(self.exchange("sign-in").status_code, 401)
        self.user["is_anonymous"] = False
        self.user["email_confirmed_at"] = None
        self.assertEqual(self.exchange("sign-in").status_code, 401)
        self.user["email_confirmed_at"] = "2026-01-01T00:00:00Z"
        self.get.return_value.status_code = 401
        self.assertEqual(self.exchange("sign-in").status_code, 401)
        self.get.return_value.status_code = 302
        self.assertEqual(self.exchange("sign-in").status_code, 503)
        self.get.side_effect = requests.Timeout("fixture")
        self.assertEqual(self.exchange("sign-in").status_code, 503)
        self.assertEqual(self.count_links(), 0)
        self.assertFalse(self.get.call_args.kwargs["allow_redirects"])
        self.assertEqual(self.get.call_args.args[0], self.origin + "/auth/v1/user")
        with self.c.session_transaction() as session:
            self.assertNotIn("account_id", session)

    def test_verified_provider_requires_one_valid_mailbox_before_sign_in(self):
        for email in (
            "   ", "qa@example.invalid\n", "qa@example.invalid,other@example.invalid",
            "not-an-address", "qa@localhost",
        ):
            with self.subTest(email=email):
                self.user["email"] = email
                self.assertEqual(self.exchange("sign-in").status_code, 401)
                self.assertEqual(self.account_rows(), [])
                self.assertEqual(self.count_links(), 0)
                self.assertNotIn("account_id", self.bridge())

    def test_verified_provider_rejects_blank_signup_without_local_writes(self):
        self.user["email"] = "   "
        self.assertEqual(self.exchange("sign-up").status_code, 401)
        self.assertEqual(self.account_rows(), [])
        self.assertEqual(self.count_links(), 0)
        self.assertNotIn("account_id", self.bridge())
        self.user["email"] = "QA@Example.invalid"
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        self.assertEqual(self.account_rows()[0]["email"], "qa@example.invalid")
        self.assertEqual(self.count_links(), 1)

    def test_link_requires_both_account_proofs_and_no_email_autolink(self):
        self.register()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 403)
        self.verify_email()
        self.assertEqual(self.exchange("sign-in").status_code, 403)
        self.assertEqual(self.exchange("link", password="wrong password").status_code, 403)
        self.user["email"] = "relay@example.invalid"
        self.assertEqual(self.exchange("link", password=self.password).status_code, 403)
        self.user["email"] = "qa@example.invalid"
        self.assertEqual(self.count_links(), 0)
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.assertEqual(self.count_links(), 1)

    def test_linked_login_preserves_account_and_restricts_writes(self):
        original = self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        expiry = int(time.time()) + 60
        token = self.token(exp=expiry)
        self.assertEqual(self.exchange("sign-in", token).status_code, 204)
        with self.c.session_transaction() as session:
            self.assertEqual(session["account_id"], original["id"])
            self.assertLessEqual(session["bridge_until"], expiry)
            self.assertNotIn(token, str(dict(session)))
        page = self.c.get("/account")
        self.assertIn(b"Free", page.data)
        self.assertEqual(self.c.post("/billing/checkout", data={"csrf": self.csrf("/account")}).status_code, 403)
        self.assertEqual(self.c.post("/account/email/resend", data={"csrf": self.csrf("/account")}).status_code, 403)
        with self.c.session_transaction() as session:
            session["bridge_until"] = int(time.time()) - 1
        self.assertEqual(self.c.get("/account").status_code, 302)
        with self.c.session_transaction() as session:
            self.assertNotIn("account_id", session)

    def test_linked_identity_cannot_replace_another_account_session(self):
        original = self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        second = uuid.uuid4().hex
        with self.db.begin() as conn:
            conn.execute(accounts.insert().values(
                id=second, email="other@example.invalid", password_hash=original["password_hash"],
                verified_at=int(time.time()),
            ))
        self.logout_local()
        self.assertEqual(self.c.post("/login", data={
            "email": "other@example.invalid", "password": self.password, "csrf": self.csrf("/login"),
        }).status_code, 303)
        self.assertEqual(self.exchange("sign-in").status_code, 409)
        self.user["email"] = "other@example.invalid"
        self.assertEqual(self.exchange("link", password=self.password).status_code, 409)
        self.assertEqual(self.count_links(), 1)
        with self.c.session_transaction() as session:
            self.assertEqual(session["account_id"], second)

    def test_link_removal_and_session_version_revoke_local_bridge(self):
        original = self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        with self.db.begin() as conn:
            conn.execute(accounts.update().where(accounts.c.id == original["id"]).values(session_version=1))
        self.assertEqual(self.c.get("/account").status_code, 302)
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        with self.db.begin() as conn:
            conn.execute(identity_links.delete())
        self.assertEqual(self.c.get("/account").status_code, 302)
        self.assertEqual(self.exchange("sign-in").status_code, 403)

    def test_bridge_session_passes_signed_in_gate_but_not_premium_or_writes(self):
        self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        self.assertEqual(self.c.get("/account").status_code, 200)
        self.assertEqual(self.c.get("/paper").status_code, 200)
        self.assertEqual(self.c.post("/analytics/explain").status_code, 403)
        with self.c.session_transaction() as session:
            session["bridge_until"] = int(time.time()) - 1
        self.assertEqual(self.c.get("/paper").status_code, 200)
        with self.c.session_transaction() as session:
            self.assertNotIn("account_id", session)


    def bridge_session(self):
        self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)

    def set_bridge(self, **values):
        with self.c.session_transaction() as session:
            session.update(values)

    def bridge(self):
        with self.c.session_transaction() as session:
            return dict(session)

    def test_bridge_billing_forms_require_password_sign_in(self):
        self.bridge_session()
        api = self.sandbox()
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(stripe_customer="cus_qa"))
        actions = (("/", "/billing/checkout"), ("/pricing", "/billing/checkout"),
                   ("/account", "/billing/portal"))
        token = self.csrf("/account")
        for page, action in actions:
            with self.subTest(page=page):
                body = self.c.get(page).get_data(as_text=True)
                self.assertNotIn(f'action="{action}"', body)
                self.assertRegex(body, r'href="/login">Sign in with your (North Signal )?password</a>')
                self.assertEqual(self.c.post(action, data={"csrf": token}).status_code, 403)
        self.assertEqual(self.password_login(self.c).status_code, 303)
        for page, action in actions:
            with self.subTest(password_session=page):
                self.assertIn(f'action="{action}"', self.c.get(page).get_data(as_text=True))
        self.assertFalse(api.mock_calls)

    def test_bridge_premium_explanation_requires_password_sign_in(self):
        self.bridge_session()
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(premium_until=int(time.time()) + 600))
        self.assertIn(b"AI explanations are offline", self.c.get("/analytics").data)
        app.config.update(AI_ENABLED=True, OPENAI_KEY="fixture", OPENAI_MODEL="fixture")
        body = self.c.get("/analytics").data
        self.assertNotIn(b'action="/analytics/explain"', body)
        self.assertIn(b'href="/login">Sign in with your North Signal password', body)
        with patch("northsignal.ai.explain") as provider:
            data = dict(csrf=self.csrf("/account"), source="sample", end=analytics.SAMPLE_END)
            self.assertEqual(self.c.post("/analytics/explain", data=data).status_code, 403)
            provider.assert_not_called()
        self.assertEqual(self.password_login(self.c).status_code, 303)
        self.assertIn(b'action="/analytics/explain"', self.c.get("/analytics").data)

    def test_bridge_password_setup_instructions_follow_mail_availability(self):
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        body = self.c.get("/account").data
        self.assertIn(b"Sign out first", body)
        self.assertIn(b"Forgot your password?", body)
        login = self.c.get("/login").data
        self.assertIn(b'href="/account">Account</a>', login)
        self.assertIn(b"Sign out", login)
        self.assertNotIn(b'href="/forgot-password"', login)
        self.assertNotIn(b'href="/register"', login)
        with patch.dict(app.config, MAIL_MODE="off"):
            for path in ("/account", "/login"):
                self.assertNotIn(b"Forgot your password?", self.c.get(path).data)
        self.logout_local()
        signed_out = self.c.get("/login").data
        self.assertIn(b'href="/forgot-password"', signed_out)
        self.assertIn(b'href="/register"', signed_out)

    def test_refresh_extends_a_live_session_but_never_past_the_token(self):
        self.bridge_session()
        self.assertIn("bridge_started", self.bridge())
        self.set_bridge(bridge_until=int(time.time()) + 5)
        self.assertEqual(self.exchange("refresh", self.token(exp=int(time.time()) + 4000)).status_code, 204)
        until = self.bridge()["bridge_until"]
        self.assertGreater(until, time.time() + SESSION_SECONDS - 10)
        self.assertLessEqual(until, time.time() + SESSION_SECONDS)
        self.assertEqual(self.exchange("refresh", self.token(exp=int(time.time()) + 40)).status_code, 204)
        self.assertLessEqual(self.bridge()["bridge_until"], time.time() + 40)

    def test_refresh_stops_at_the_absolute_session_age(self):
        self.bridge_session()
        self.set_bridge(bridge_started=int(time.time()) - MAX_SESSION_SECONDS + 60)
        self.assertEqual(self.exchange("refresh").status_code, 204)
        self.assertLessEqual(self.bridge()["bridge_until"], time.time() + 61)
        self.set_bridge(bridge_started=int(time.time()) - MAX_SESSION_SECONDS - 1)
        self.assertEqual(self.exchange("refresh").status_code, 401)
        self.assertNotIn("account_id", self.bridge())

    def test_a_session_without_a_start_time_cannot_be_refreshed(self):
        self.bridge_session()
        with self.c.session_transaction() as session:
            del session["bridge_started"]
        self.assertEqual(self.exchange("refresh").status_code, 401)
        self.assertNotIn("account_id", self.bridge())

    def test_provider_revocation_ends_the_session_and_an_outage_never_extends_it(self):
        self.bridge_session()
        near = int(time.time()) + 20
        self.set_bridge(bridge_until=near)
        self.get.return_value.status_code = 503
        self.assertEqual(self.exchange("refresh").status_code, 503)
        self.assertEqual(self.bridge()["bridge_until"], near)
        self.assertIn("account_id", self.bridge())
        self.get.return_value.status_code = 401
        self.assertEqual(self.exchange("refresh").status_code, 401)
        self.assertNotIn("account_id", self.bridge())
        self.assertNotIn("bridge_until", self.bridge())
        self.assertEqual(self.c.get("/account").status_code, 302)

    def test_refresh_needs_a_matching_live_bridge_session(self):
        self.assertEqual(self.exchange("refresh").status_code, 303)  # signed out: sign in first
        self.get.assert_not_called()
        self.local_verified()  # a password session is not a bridge session
        self.assertEqual(self.exchange("refresh").status_code, 403)
        self.get.assert_not_called()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        other = str(uuid.uuid4())
        self.user["id"] = other
        self.assertEqual(self.exchange("refresh", self.token(sub=other)).status_code, 403)
        until = self.bridge()["bridge_until"]
        self.user["id"] = self.subject
        self.assertEqual(self.exchange("refresh", csrf=False).status_code, 400)
        self.assertEqual(self.bridge()["bridge_until"], until)

    def test_refresh_fails_when_off_expired_or_unlinked(self):
        self.bridge_session()
        app.config["IDENTITY_BRIDGE"] = False
        self.assertEqual(self.exchange("refresh").status_code, 404)
        app.config["IDENTITY_BRIDGE"] = True
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        self.set_bridge(bridge_until=int(time.time()) - 1)
        self.assertEqual(self.exchange("refresh").status_code, 303)
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        with self.db.begin() as conn:
            conn.execute(identity_links.delete())
        self.assertEqual(self.exchange("refresh").status_code, 303)
        self.assertNotIn("account_id", self.bridge())

    def test_logout_of_a_bridge_session_hands_off_to_the_browser(self):
        self.bridge_session()
        res = self.c.post("/logout", data={"csrf": self.csrf("/account")})
        self.assertEqual(res.status_code, 303)
        self.assertTrue(res.headers["Location"].endswith("/paper"))
        marker = [h for h in res.headers.getlist("Set-Cookie") if h.startswith("north_signed_out=1")]
        self.assertEqual(len(marker), 1)
        for part in ("Max-Age=120", "SameSite=Lax", "Path=/"):
            self.assertIn(part, marker[0])
        self.assertNotIn("HttpOnly", marker[0])  # the page script must read it
        self.assertNotIn("account_id", self.bridge())

    def test_logout_of_a_password_session_sets_no_marker(self):
        self.local_verified()
        res = self.c.post("/logout", data={"csrf": self.csrf("/account")})
        self.assertEqual(res.status_code, 303)
        self.assertNotIn("/paper", res.headers["Location"])
        self.assertFalse([h for h in res.headers.getlist("Set-Cookie") if "north_signed_out" in h])

    def test_paper_page_marks_only_a_live_bridge_session(self):
        with patch.dict(os.environ, SUPABASE_URL=self.origin, SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture"):
            page = self.c.get("/paper").data
            self.assertIn(b'id="paper-identity-bridge"', page)
            self.assertNotIn(b'data-active="1"', page)
            self.local_verified()
            self.assertNotIn(b'data-active="1"', self.c.get("/paper").data)
            self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
            self.logout_local()
            self.assertEqual(self.exchange("sign-in").status_code, 204)
            self.assertIn(b'data-active="1"', self.c.get("/paper").data)
            self.set_bridge(bridge_until=int(time.time()) - 1)
            self.assertNotIn(b'data-active="1"', self.c.get("/paper").data)

    # Slice 3: sign-up from a verified Supabase identity, and unlinking.

    def account_rows(self):
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute(sa.select(accounts)).mappings()]

    def password_login(self, client, password=None, email="qa@example.invalid"):
        token = re.search(
            rb'name="csrf" value="([^"]+)"', client.get("/login").data
        ).group(1).decode()
        return client.post("/login", data=dict(
            email=email, password=self.password if password is None else password, csrf=token,
        ))

    def unlink(self, password=None, csrf=True, client=None):
        client = client or self.c
        data = {}
        if csrf:
            data["csrf"] = re.search(
                rb'name="csrf" value="([^"]+)"', client.get("/account").data
            ).group(1).decode()
        if password is not None:
            data["password"] = password
        return client.post("/account/identity/unlink", data=data)

    def set_password_by_email(self, new_password):
        email = "qa@example.invalid"
        token = self.csrf("/forgot-password")
        self.assertEqual(self.c.post("/forgot-password", data={"email": email, "csrf": token}).status_code, 200)
        code = self.mail_code("Subject: Reset")
        res = self.c.post("/reset-password", data=dict(
            csrf=token, email=email, code=code, password=new_password,
        ))
        self.assertEqual(res.status_code, 200)

    def test_sign_up_creates_a_verified_linked_account_with_no_known_password(self):
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        (account,) = self.account_rows()
        self.assertEqual(account["email"], "qa@example.invalid")
        self.assertIsNotNone(account["verified_at"])
        self.assertEqual(self.count_links(), 1)
        self.assertIn("bridge_until", self.bridge())
        self.assertEqual(self.c.get("/account").status_code, 200)
        self.logout_local()
        self.assertEqual(self.password_login(self.c).status_code, 401)
        self.assertEqual(self.password_login(self.c, "").status_code, 400)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(jobs)), 0)
        self.assertEqual(self.exchange("sign-in").status_code, 204)

    def test_sign_up_for_an_identity_that_is_already_linked_just_signs_in(self):
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        self.assertEqual(len(self.account_rows()), 1)
        self.assertEqual(self.count_links(), 1)
        self.assertIn("bridge_until", self.bridge())

    def test_sign_up_refuses_an_account_that_already_has_the_email_and_changes_nothing(self):
        self.local_verified()
        self.logout_local()
        before = self.account_rows()
        self.assertEqual(self.exchange("sign-up").status_code, 409)
        self.assertEqual(self.account_rows(), before)
        self.assertEqual(self.count_links(), 0)
        self.assertNotIn("bridge_until", self.bridge())
        self.assertEqual(self.password_login(self.c).status_code, 303)

    def test_sign_up_reclaims_an_unverified_account_that_was_never_paid_for(self):
        squatter = self.register()
        token = self.csrf("/forgot-password")
        self.assertEqual(
            self.c.post("/forgot-password", data={"email": "qa@example.invalid", "csrf": token}).status_code, 200
        )
        pending_code = self.mail_code("Subject: Reset")
        old_cookie = self.c.get_cookie("north_session").value
        self.logout_local()
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        (account,) = self.account_rows()
        self.assertEqual(account["id"], squatter["id"])
        self.assertIsNotNone(account["verified_at"])
        self.assertGreater(account["session_version"], squatter["session_version"])
        self.assertNotEqual(account["password_hash"], squatter["password_hash"])
        self.assertEqual(self.count_links(), 1)
        other = app.test_client()
        other.set_cookie("north_session", old_cookie)
        self.assertEqual(other.get("/account").status_code, 302)
        # An emailed code requested before the reclaim is dead, and so is the old password.
        self.logout_local()
        reset = dict(csrf=self.csrf("/reset-password"), email="qa@example.invalid",
                     code=pending_code, password="a different passphrase")
        self.assertEqual(self.c.post("/reset-password", data=reset).status_code, 400)
        self.assertEqual(self.password_login(self.c).status_code, 401)

    def test_sign_up_never_reclaims_an_account_with_a_payment_trail(self):
        self.register()
        self.logout_local()
        before = self.account_rows()
        for column, value in (
            ("stripe_customer", "cus_fixture"),
            ("checkout_session", "cs_fixture"),
            ("premium_until", int(time.time()) + 600),
        ):
            with self.subTest(column=column):
                with self.db.begin() as conn:
                    conn.execute(accounts.update().values({column: value}))
                self.assertEqual(self.exchange("sign-up").status_code, 409)
                self.assertEqual(self.count_links(), 0)
                with self.db.begin() as conn:
                    conn.execute(accounts.update().values({column: before[0][column]}))
        self.assertEqual(self.account_rows(), before)

    def test_sign_up_needs_the_bridge_csrf_a_confirmed_email_and_a_signed_out_browser(self):
        app.config["IDENTITY_BRIDGE"] = False
        self.assertEqual(self.exchange("sign-up").status_code, 404)
        self.get.assert_not_called()
        app.config["IDENTITY_BRIDGE"] = True
        self.assertEqual(self.exchange("sign-up", csrf=False).status_code, 400)
        self.get.assert_not_called()
        self.user["email_confirmed_at"] = None
        self.assertEqual(self.exchange("sign-up").status_code, 401)
        self.user["is_anonymous"] = True
        self.user["email_confirmed_at"] = "2026-01-01T00:00:00Z"
        self.assertEqual(self.exchange("sign-up").status_code, 401)
        self.user["is_anonymous"] = False
        self.assertEqual(self.account_rows(), [])
        # Someone already signed in with a password cannot create another account from here.
        self.register()
        self.user["email"] = "other@example.invalid"
        self.assertEqual(self.exchange("sign-up").status_code, 409)
        self.assertEqual(len(self.account_rows()), 1)
        self.assertEqual(self.count_links(), 0)

    def test_sign_up_attempts_are_limited_per_email(self):
        self.local_verified()
        self.logout_local()
        results = [self.exchange("sign-up").status_code for _ in range(6)]
        self.assertEqual(results, [409] * 5 + [429])

    def test_unlink_removes_the_link_ends_linked_sessions_and_allows_a_new_link(self):
        self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        linked = self.c
        self.assertEqual(linked.get("/account").status_code, 200)
        self.c = app.test_client()
        self.assertEqual(self.password_login(self.c).status_code, 303)
        self.assertEqual(self.unlink(self.password).status_code, 303)
        self.assertEqual(self.count_links(), 0)
        self.assertEqual(linked.get("/account").status_code, 302)  # the linked session ended
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 403)
        self.assertEqual(self.password_login(self.c).status_code, 303)
        self.subject = str(uuid.uuid4())
        self.user["id"] = self.subject
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.assertEqual(self.count_links(), 1)

    def test_unlink_needs_a_password_session_the_password_and_csrf(self):
        self.bridge_session()
        # A linked session cannot unlink, even with the right password.
        self.assertEqual(self.unlink(self.password).status_code, 403)
        self.assertEqual(self.count_links(), 1)
        self.logout_local()
        # Signed out: sent to sign in, nothing changes.
        res = self.unlink(self.password, csrf=False)
        self.assertEqual(res.status_code, 303)
        self.assertEqual(self.count_links(), 1)
        self.assertEqual(self.password_login(self.c).status_code, 303)
        self.assertEqual(self.unlink(self.password, csrf=False).status_code, 400)
        self.assertEqual(self.unlink("not the password").status_code, 403)
        self.assertEqual(self.unlink().status_code, 403)
        self.assertEqual(self.count_links(), 1)
        self.assertEqual(self.unlink(self.password).status_code, 303)
        self.assertEqual(self.count_links(), 0)
        # Nothing left to remove.
        self.assertEqual(self.unlink(self.password).status_code, 409)

    def test_unlink_is_limited_and_off_when_the_bridge_is_off(self):
        self.local_verified()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        results = [self.unlink("not the password").status_code for _ in range(6)]
        self.assertEqual(results, [403] * 5 + [429])
        self.assertEqual(self.count_links(), 1)
        app.config["IDENTITY_BRIDGE"] = False
        self.assertEqual(self.unlink(self.password).status_code, 404)
        self.assertEqual(self.count_links(), 1)

    def test_an_account_made_by_sign_up_can_unlink_only_after_it_sets_a_password(self):
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        self.assertEqual(self.unlink(self.password).status_code, 403)  # linked session
        self.logout_local()
        self.set_password_by_email("a brand new passphrase")
        self.assertEqual(self.password_login(self.c, "a brand new passphrase").status_code, 303)
        self.assertEqual(self.unlink("a brand new passphrase").status_code, 303)
        self.assertEqual(self.count_links(), 0)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 403)

    def test_unlink_itself_refuses_a_linked_session_even_if_the_write_block_is_bypassed(self):
        from flask import g, session
        from werkzeug.exceptions import Forbidden
        from northsignal import identity

        self.bridge_session()
        (account,) = self.account_rows()
        with app.test_request_context("/account/identity/unlink", method="POST"):
            # Everything else is right: the real account, its session version and its password.
            g.account = {"id": account["id"]}
            session["session_version"] = account["session_version"]
            session["bridge_until"] = int(time.time()) + 100
            with self.assertRaises(Forbidden):
                identity.unlink_account(self.password)
        self.assertEqual(self.count_links(), 1)

    def test_the_account_page_offers_unlink_only_to_a_linked_password_session(self):
        self.local_verified()
        self.assertNotIn(b"/account/identity/unlink", self.c.get("/account").data)
        self.assertEqual(self.exchange("link", password=self.password).status_code, 204)
        self.assertIn(b"/account/identity/unlink", self.c.get("/account").data)
        app.config["IDENTITY_BRIDGE"] = False
        self.assertNotIn(b"/account/identity/unlink", self.c.get("/account").data)
        app.config["IDENTITY_BRIDGE"] = True
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        self.assertNotIn(b"/account/identity/unlink", self.c.get("/account").data)


    # Slice 4: Apple "Hide My Email" addresses. Apple hands the provider a random relay address,
    # so nothing about it can match an account's own email. These rules must hold with the
    # provider's own claims ignored: only the confirmed, lowercased address and the subject count.

    relay = "Hidden.Name_4f2@PrivateRelay.AppleID.com"

    def use_apple_relay(self, address=None):
        self.user["email"] = address or self.relay
        self.user["app_metadata"] = {"provider": "apple", "providers": ["apple"]}

    def test_apple_hidden_email_signs_up_as_its_own_account_and_sign_in_follows_the_subject(self):
        self.use_apple_relay()
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        (account,) = self.account_rows()
        self.assertEqual(account["email"], "hidden.name_4f2@privaterelay.appleid.com")
        self.assertIsNotNone(account["verified_at"])
        self.assertEqual(self.count_links(), 1)
        self.logout_local()
        self.assertEqual(self.password_login(self.c, email=account["email"]).status_code, 401)
        # Apple can issue a different address for the same person; the subject is the identity.
        self.use_apple_relay("someone.else@private.icloud.com")
        self.assertEqual(self.exchange("sign-in").status_code, 204)
        (same,) = self.account_rows()
        self.assertEqual(same["id"], account["id"])
        self.assertEqual(same["email"], account["email"])

    def test_apple_hidden_email_never_attaches_to_an_account_with_another_address(self):
        original = self.local_verified()
        before = self.account_rows()
        self.use_apple_relay()
        self.assertEqual(self.exchange("link", password=self.password).status_code, 403)
        self.assertEqual(self.count_links(), 0)
        self.logout_local()
        self.assertEqual(self.exchange("sign-in").status_code, 403)
        self.assertEqual(self.account_rows(), before)
        # The only way in with that address is a separate account; the first one is left alone.
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        rows = self.account_rows()
        self.assertEqual(len(rows), 2)
        self.assertIn(before[0], rows)
        with self.db.connect() as conn:
            linked = conn.scalar(sa.select(identity_links.c.account_id))
        self.assertNotEqual(linked, before[0]["id"])
        self.c = app.test_client()
        self.assertEqual(self.password_login(self.c).status_code, 303)

    def test_a_second_apple_identity_cannot_take_over_a_hidden_email_account(self):
        self.use_apple_relay()
        self.assertEqual(self.exchange("sign-up").status_code, 204)
        self.logout_local()
        before = self.account_rows()
        self.subject = str(uuid.uuid4())
        self.user["id"] = self.subject
        self.assertEqual(self.exchange("sign-up").status_code, 409)
        self.assertEqual(self.exchange("sign-in").status_code, 403)
        self.assertEqual(self.account_rows(), before)
        self.assertEqual(self.count_links(), 1)


class ProxyTests(unittest.TestCase):
    def peer(self, hops, forwarded):
        from flask import Flask, request
        from northsignal import proxy

        probe = Flask(__name__)

        @probe.get("/")
        def show():
            return request.remote_addr or ""

        proxy.install(probe, hops)
        return probe.test_client().get(
            "/", headers={"X-Forwarded-For": forwarded}, environ_overrides={"REMOTE_ADDR": "10.0.0.1"}
        ).get_data(as_text=True)

    def test_header_is_ignored_by_default(self):
        for hops in ("", "0", None):
            self.assertEqual(self.peer(hops, "203.0.113.9"), "10.0.0.1")

    def test_one_hop_uses_last_entry_and_ignores_spoofed_first(self):
        self.assertEqual(self.peer("1", "198.51.100.77, 203.0.113.9"), "203.0.113.9")

    def test_two_hops_skip_one_trusted_proxy(self):
        self.assertEqual(self.peer("2", "198.51.100.77, 203.0.113.9, 192.0.2.4"), "203.0.113.9")

    def test_three_hops_match_render_chain_and_ignore_spoofed_prefix(self):
        # Shape observed on Render: client, Cloudflare edge, Render internal router.
        chain = "203.0.113.9, 172.71.0.1, 10.0.0.2"
        self.assertEqual(self.peer("3", chain), "203.0.113.9")
        self.assertEqual(self.peer("3", "198.51.100.77, " + chain), "203.0.113.9")
        # A shorter chain than expected keeps the socket address instead of trusting the client.
        self.assertEqual(self.peer("3", "172.71.0.1, 10.0.0.2"), "10.0.0.1")

    def test_invalid_hop_counts_are_rejected(self):
        from northsignal import proxy

        for bad in ("-1", "4", "x", "1.5", "１"):
            with self.assertRaises(ValueError):
                proxy.parse_hops(bad)


class AccessTests(PlatformCase):
    """Every endpoint has one declared level, and each level holds for each kind of visitor."""

    PUBLIC_PAGES = ("/", "/pricing", "/paper", "/health", "/analytics", "/strategy-lab", "/login",
                    "/terms", "/privacy", "/feedback", "/robots.txt")

    def test_every_endpoint_declares_exactly_one_known_level(self):
        from northsignal import access

        self.assertEqual(set(app.view_functions), set(access.RULES))
        self.assertTrue(set(access.RULES.values()) <= set(access.LEVELS))

    def test_undeclared_endpoint_is_refused_and_bad_levels_rejected(self):
        from flask import Flask
        from northsignal import access

        probe = Flask(__name__)
        probe.add_url_rule("/declared", "declared", lambda: "ok")
        probe.add_url_rule("/new-page", "new_page", lambda: "secret")
        access.install(probe, {"declared": access.ANYONE})
        client = probe.test_client()
        self.assertEqual(client.get("/declared").status_code, 200)
        refused = client.get("/new-page")
        self.assertEqual(refused.status_code, 403)
        self.assertNotIn(b"secret", refused.data)
        self.assertEqual(client.get("/no-such-route").status_code, 404)
        with self.assertRaises(ValueError):
            access.install(Flask(__name__), {"declared": "admins"})

    def expect(self, premium_status, checkout_status, account_status=200):
        for path in self.PUBLIC_PAGES:
            with self.subTest(path=path):
                self.assertEqual(self.c.get(path).status_code, 200)
        self.assertEqual(self.c.get("/no-such-page").status_code, 404)
        self.assertEqual(self.c.get("/account").status_code, account_status)
        # Premium gate; with no CSRF token a permitted request then stops at the view's own check.
        self.assertEqual(self.c.post("/analytics/explain").status_code, premium_status)
        self.sandbox()
        self.assertEqual(self.c.post("/billing/checkout").status_code, checkout_status)

    def expire(self):
        with self.db.begin() as conn:
            conn.execute(accounts.update().values(preview_until=1, premium_until=0))

    def test_signed_out_visitor(self):
        self.expect(premium_status=403, checkout_status=401, account_status=302)
        self.assertTrue(self.c.get("/account").headers["Location"].endswith("/login"))
        resend = self.c.post("/account/email/resend")
        self.assertEqual(resend.status_code, 303)
        self.assertTrue(resend.headers["Location"].endswith("/login"))

    def test_signed_in_unverified(self):
        self.register()
        self.expect(premium_status=403, checkout_status=403)

    def test_signed_in_verified(self):
        self.register()
        self.verify_email()
        self.expect(premium_status=403, checkout_status=400)

    def test_premium_preview(self):
        self.preview()
        self.expect(premium_status=400, checkout_status=403)

    def test_expired_premium(self):
        self.preview()
        self.expire()
        self.expect(premium_status=403, checkout_status=403)

    def test_feature_switches_answer_before_sign_in(self):
        # Switched-off features answer the same signed in or not, and hide nothing new.
        for path in ("/billing/checkout", "/billing/portal"):
            self.assertEqual(self.c.post(path).status_code, 503)
        self.assertEqual(self.c.post("/account/identity/link").status_code, 404)

    def test_session_is_recognized_on_simulator_and_feed_pages(self):
        account = self.register()
        with self.db.begin() as conn:
            conn.execute(accounts.update().where(accounts.c.id == account["id"]).values(session_version=1))
        # A revoked session is now cleared on the simulator too, not only on account pages.
        self.assertEqual(self.c.get("/paper").status_code, 200)
        with self.c.session_transaction() as session:
            self.assertNotIn("account_id", session)


class MigrationTests(PlatformCase):
    start_revision = "0001_accounts"

    def test_existing_account_entitlement_and_login_survive_upgrade(self):
        from werkzeug.security import generate_password_hash

        original = {
            "id": uuid.uuid4().hex,
            "email": "existing@example.invalid",
            "hash": generate_password_hash("original test passphrase"),
            "until": int(time.time()) + 1200,
        }
        with self.db.begin() as conn:
            conn.execute(
                sa.text(
                    "insert into accounts (id,email,password_hash,premium_until,stripe_customer) "
                    "values (:id,:email,:hash,:until,'cus_old')"
                ),
                original,
            )
        migrate(self.db)
        with self.db.connect() as conn:
            saved = conn.execute(sa.select(accounts)).mappings().one()
        self.assertEqual(saved["password_hash"], original["hash"])
        self.assertEqual(saved["premium_until"], original["until"])
        self.assertEqual(saved["stripe_customer"], "cus_old")
        self.assertIsNone(saved["verified_at"])
        self.assertTrue(sa.inspect(self.db).has_table("identity_links"))
        with self.c.session_transaction() as session:
            session["account_id"] = original["id"]
        res = self.c.get("/account")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Premium", res.data)
        res = self.c.post("/account/email/resend", data={"csrf": self.csrf("/account")})
        self.assertEqual(res.status_code, 200)
        self.verify_email()
