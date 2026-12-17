"""Exercise Flask and the pinned Stripe SDK together, stopping at the HTTP transport."""

import json
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
import sqlalchemy as sa

from northsignal import analytics
from northsignal.db import accounts
from test_platform import PlatformCase


PRICE = {
    "object": "price", "id": "price_fixture", "active": True, "livemode": False,
    "currency": "usd", "unit_amount": 1299,
    "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
}
CUSTOMER = {"object": "customer", "id": "cus_qa", "livemode": False}
CHECKOUT = {
    "object": "checkout.session", "id": "cs_test_qa", "customer": "cus_qa",
    "mode": "subscription", "livemode": False, "url": "https://checkout.stripe.com/fixture",
}


def response(payload):
    result = requests.Response()
    result.status_code = 200
    result.headers["Content-Type"] = "application/json"
    result._content = json.dumps(payload).encode()
    return result


def subscriptions(status, until):
    return response({
        "object": "list", "url": "/v1/subscriptions", "has_more": False,
        "data": [{
            "object": "subscription", "id": "sub_qa", "customer": "cus_qa",
            "status": status, "livemode": False,
            "items": {"object": "list", "data": [{
                "object": "subscription_item", "price": PRICE, "current_period_end": until,
            }]},
        }],
    })


class BillingAcceptanceTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.configure_sandbox()
        self.send = self.enterContext(patch("requests.Session.send"))
        self.account = self.register()
        self.verify_email()
        self.token = self.csrf("/pricing")

    def checkout(self):
        return self.c.post("/billing/checkout", data={"csrf": self.token})

    def request_at(self, index, method, path):
        req = self.send.call_args_list[index].args[0]
        url = urlsplit(req.url)
        self.assertEqual((req.method, url.scheme, url.netloc, url.path),
                         (method, "https", "api.stripe.com", "/v1/" + path))
        return req

    def assert_access(self, premium):
        # Exercise both Premium routes without fetching a single market price.
        with (
            patch.object(analytics, "current_end", return_value=analytics.SAMPLE_END),
            patch.object(analytics, "historical_prices",
                         return_value=analytics.sample_candles("BTC-USD")) as fetch,
        ):
            for path in ("/analytics", "/strategy-lab"):
                result = self.c.get(path + "?source=coinbase")
                self.assertEqual(result.status_code, 200 if premium else 403)
            self.assertEqual(fetch.call_count, 2 if premium else 0)

    def test_mismatched_price_stops_before_customer_creation(self):
        for changes in (
            {"livemode": True}, {"active": False}, {"currency": "eur"}, {"unit_amount": 1300},
            {"recurring": None}, {"recurring": {**PRICE["recurring"], "interval": "year"}},
            {"recurring": {**PRICE["recurring"], "interval_count": 2}},
            {"recurring": {**PRICE["recurring"], "usage_type": "metered"}},
        ):
            with self.subTest(changes=changes):
                self.send.reset_mock()
                self.send.side_effect = [response({**PRICE, **changes})]
                self.assertEqual(self.checkout().status_code, 503)
                self.assertEqual(self.send.call_count, 1)
                self.request_at(0, "GET", "prices/price_fixture")

    def test_trial_renewal_lapse_and_recovery_follow_the_current_period(self):
        self.send.side_effect = [response(PRICE), response(CUSTOMER), response(CHECKOUT)]
        self.assertEqual(self.checkout().status_code, 303)
        now = int(time.time())
        for index, (status, until, premium) in enumerate((
            ("trialing", now + 600, True),
            ("active", now + 3600, True),
            ("past_due", now + 3600, False),
            ("unpaid", now + 3600, False),
            ("active", now + 7200, True),
            ("active", now - 60, False),
        )):
            with self.subTest(status=status, until=until):
                self.send.side_effect = [subscriptions(status, until)]
                self.assertEqual(self.send_event(f"evt_{index}").status_code, 204)
                self.assert_access(premium)
                with self.db.connect() as conn:
                    expiry = conn.scalar(sa.select(accounts.c.premium_until))
                if premium:
                    self.assertEqual(expiry, until)
                else:
                    self.assertLessEqual(expiry, now)

    def test_checkout_to_cancellation_through_the_sdk(self):
        until = int(time.time()) + 3600
        portal = {"object": "billing_portal.session", "url": "https://billing.stripe.com/fixture"}
        self.send.side_effect = [
            response(PRICE), response(CUSTOMER), response(CHECKOUT),
            subscriptions("incomplete", until), subscriptions("active", until),
            response(portal), subscriptions("canceled", until),
        ]
        checkout = self.checkout()
        self.assertEqual((checkout.status_code, checkout.location), (303, CHECKOUT["url"]))
        self.request_at(0, "GET", "prices/price_fixture")
        customer = self.request_at(1, "POST", "customers")
        self.assertEqual(parse_qs(customer.body), {"metadata[north_account]": [self.account["id"]]})
        session = self.request_at(2, "POST", "checkout/sessions")
        self.assertEqual(parse_qs(session.body), {
            "customer": ["cus_qa"], "client_reference_id": [self.account["id"]],
            "mode": ["subscription"], "line_items[0][price]": ["price_fixture"],
            "line_items[0][quantity]": ["1"], "success_url": ["http://localhost:5000/account"],
            "cancel_url": ["http://localhost:5000/pricing"],
        })
        self.assertIn(b"<dd>Free</dd>", self.c.get("/account").data)
        self.assert_access(False)

        # Even a signed completion is insufficient until the subscription is active.
        self.assertEqual(self.send_event("evt_checkout", "checkout.session.completed").status_code, 204)
        lookup = self.request_at(3, "GET", "subscriptions")
        self.assertEqual(parse_qs(urlsplit(lookup.url).query)["customer"], ["cus_qa"])
        self.assert_access(False)
        for _ in range(2):
            self.assertEqual(self.send_event("evt_active").status_code, 204)
        self.assertEqual(self.send.call_count, 5)
        self.assert_access(True)

        manage = self.c.post("/billing/portal", data={"csrf": self.csrf("/account")})
        self.assertEqual((manage.status_code, manage.location), (303, portal["url"]))
        portal_request = self.request_at(5, "POST", "billing_portal/sessions")
        self.assertEqual(parse_qs(portal_request.body), {
            "customer": ["cus_qa"], "return_url": ["http://localhost:5000/account"],
        })
        self.assertEqual(self.send_event("evt_end", "customer.subscription.deleted").status_code, 204)
        self.assert_access(False)
        self.assertEqual(self.send.call_count, 7)

    def test_lost_checkout_response_retries_the_same_customer_and_session(self):
        self.send.side_effect = [
            response(PRICE), response(CUSTOMER), requests.Timeout("lost response"),
            response(PRICE), response(CUSTOMER), response(CHECKOUT),
        ]
        self.assertEqual(self.checkout().status_code, 503)
        with self.db.connect() as conn:
            row = conn.execute(sa.select(accounts)).mappings().one()
            self.assertIsNone(row["stripe_customer"])
            self.assertIsNone(row["checkout_session"])
            self.assertEqual(row["premium_until"], 0)
        self.assertEqual(self.checkout().location, CHECKOUT["url"])
        with self.db.connect() as conn:
            row = conn.execute(sa.select(accounts)).mappings().one()
            self.assertEqual(row["stripe_customer"], CUSTOMER["id"])
            self.assertEqual(row["checkout_session"], CHECKOUT["id"])
        for index, path in ((1, "customers"), (2, "checkout/sessions")):
            first = self.request_at(index, "POST", path)
            retry = self.request_at(index + 3, "POST", path)
            self.assertTrue(first.headers["Idempotency-Key"])
            self.assertEqual(first.headers["Idempotency-Key"], retry.headers["Idempotency-Key"])
            self.assertEqual(first.body, retry.body)
        self.assert_access(False)
