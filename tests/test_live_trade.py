"""Live trading: off by default, owner's limits, preview then single-use confirm, no paper link."""

import ast
import base64
import os
import re
import threading
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from northsignal import live_trade
from web import app

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "trade-password-long-enough"
ENV = {
    live_trade.SWITCH: "on",
    live_trade.KEY_NAME: "organizations/test/apiKeys/trade",
    live_trade.PRIVATE_KEY: "-----BEGIN EC PRIVATE KEY-----\\nnot-a-real-key\\n-----END EC PRIVATE KEY-----",
    live_trade.PASSWORD: PASSWORD,
    live_trade.PRODUCTS: "ETH-USD, BTC-USD",
    live_trade.MAX_ORDER: "10",
    live_trade.MAX_DAY: "25",
}
SAME_ORIGIN = {"Origin": "http://localhost"}
PAPER_FILES = ["agent.py", "backtest.py", "market.py", "static/paper.js", "static/paper-account.js",
               "northsignal/live.py"]
# Every Coinbase call the live trade module may make. Anything else fails the test.
ALLOWED_CALLS = {
    "get_api_key_permissions", "list_orders", "get_accounts", "get_product", "get_best_bid_ask",
    "preview_market_order_buy", "preview_market_order_sell", "market_order_buy",
    "market_order_sell", "get_order",
}


def basic(password):
    return {"Authorization": "Basic " + base64.b64encode(f"owner:{password}".encode()).decode()}


def page_order(value, fees="0", status="FILLED", client_order_id=None, product="ETH-USD"):
    return {
        "order_id": "o-" + value, "client_order_id": client_order_id or live_trade.PREFIX + value,
        "product_id": product, "side": "BUY", "status": status, "filled_value": value,
        "total_fees": fees, "created_time": "2026-11-30T17:52:50.123Z",
    }


class FakeCoinbase:
    """Answers only the calls the module is allowed to make, and records every call."""

    def __init__(self, can_trade=True, can_transfer=False):
        self.calls, self.forbidden = [], []
        self.permissions = {"can_view": True, "can_trade": can_trade, "can_transfer": can_transfer}
        self.orders = []
        self.accounts = [
            {"currency": "USD", "available_balance": {"value": "50.00"}, "hold": {"value": "0"}},
            {"currency": "ETH", "available_balance": {"value": "0.1"}, "hold": {"value": "0"}},
            {"currency": "DOGE", "available_balance": {"value": "5"}, "hold": {"value": "0"}},
        ]
        self.product = {"product_id": "ETH-USD", "quote_increment": "0.01", "quote_min_size": "1",
                        "base_increment": "0.0001", "base_min_size": "0.0001"}
        self.bid = "2000"
        self.preview = {"order_total": "5.55", "commission_total": "0.0333", "errs": [],
                        "base_size": "0.0027", "best_bid": "2000", "best_ask": "2001"}
        self.placed = {"success": True, "success_response": {"order_id": "abc-123"}}
        self.raise_on = set()
        self.list_hides_new = False  # True: placed orders never show up in list_orders

    def _call(self, name, **kwargs):
        self.calls.append((name, kwargs))
        if name in self.raise_on:
            raise RuntimeError("401 Unauthorized: key details here")

    def names(self):
        return [name for name, _ in self.calls]

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        self.forbidden.append(name)
        raise AttributeError(name)

    def get_api_key_permissions(self):
        self._call("get_api_key_permissions")
        return dict(self.permissions)

    def list_orders(self, **kwargs):
        self._call("list_orders", **kwargs)
        return {"orders": list(self.orders), "has_next": False}

    def get_accounts(self, **kwargs):
        self._call("get_accounts", **kwargs)
        return {"accounts": list(self.accounts), "has_next": False}

    def get_product(self, product_id):
        self._call("get_product", product_id=product_id)
        return dict(self.product, product_id=product_id)

    def get_best_bid_ask(self, product_ids):
        self._call("get_best_bid_ask", product_ids=product_ids)
        return {"pricebooks": [{"product_id": product_ids[0], "bids": [{"price": self.bid, "size": "1"}],
                                "asks": [{"price": "2001", "size": "1"}]}]}

    def preview_market_order_buy(self, product_id, quote_size):
        self._call("preview_market_order_buy", product_id=product_id, quote_size=quote_size)
        return dict(self.preview)

    def preview_market_order_sell(self, product_id, base_size):
        self._call("preview_market_order_sell", product_id=product_id, base_size=base_size)
        return dict(self.preview)

    def _book(self, client_order_id, value):
        if self.placed.get("success") and not self.list_hides_new:
            self.orders.append({**page_order(value, client_order_id=client_order_id),
                                "order_id": self.placed["success_response"]["order_id"]})
        return dict(self.placed)

    def market_order_buy(self, client_order_id, product_id, quote_size):
        self._call("market_order_buy", client_order_id=client_order_id, product_id=product_id,
                   quote_size=quote_size)
        return self._book(client_order_id, quote_size)

    def market_order_sell(self, client_order_id, product_id, base_size):
        self._call("market_order_sell", client_order_id=client_order_id, product_id=product_id,
                   base_size=base_size)
        return self._book(client_order_id, str(Decimal(base_size) * Decimal(self.bid)))

    def get_order(self, order_id):
        self._call("get_order", order_id=order_id)
        return {"order": {"order_id": order_id, "status": "FILLED", "filled_size": "0.0027",
                          "average_filled_price": "2000.5", "total_fees": "0.0333"}}


class RacingCoinbase(FakeCoinbase):
    """Holds the first order call open until another request reads today's orders (or 1 second)."""

    def __init__(self):
        super().__init__()
        self.placing = threading.Event()
        self.listed_meanwhile = threading.Event()

    def list_orders(self, **kwargs):
        if self.placing.is_set():
            self.listed_meanwhile.set()
        return super().list_orders(**kwargs)

    def market_order_buy(self, **kwargs):
        if not self.placing.is_set():
            self.placing.set()
            self.listed_meanwhile.wait(1)
        return super().market_order_buy(**kwargs)


class LiveTrade(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.fake = FakeCoinbase()
        live_trade._pending.clear()
        live_trade._unseen.clear()
        env = patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        maker = patch.object(live_trade, "make_client", side_effect=lambda: self.fake)
        maker.start()
        self.addCleanup(maker.stop)

    def tearDown(self):
        self.assertEqual(self.fake.forbidden, [], "the module asked Coinbase for something not allowed")
        self.assertTrue(set(self.fake.names()) <= ALLOWED_CALLS)

    def get(self, headers=None):
        return self.client.get("/live-trade", headers=basic(PASSWORD) if headers is None else headers)

    def post(self, path, data, headers=None):
        sent = {**basic(PASSWORD), **SAME_ORIGIN} if headers is None else headers
        return self.client.post(path, data=data, headers=sent)

    def preview(self, product="ETH-USD", side="BUY", amount="5.555"):
        return self.post("/live-trade/preview", {"product": product, "side": side, "amount": amount})

    def token(self, response):
        found = re.search(r'name="token" value="([^"]+)"', response.get_data(as_text=True))
        self.assertIsNotNone(found, response.get_data(as_text=True))
        return found.group(1)

    def orders_placed(self):
        return [call for call in self.fake.calls if call[0] in ("market_order_buy", "market_order_sell")]

    # Switched off ---------------------------------------------------------------------------

    def test_off_unless_switched_on_with_key_and_password(self):
        for name, value in [(live_trade.SWITCH, ""), (live_trade.SWITCH, "off"),
                            (live_trade.SWITCH, "yes"), (live_trade.KEY_NAME, ""),
                            (live_trade.PRIVATE_KEY, ""), (live_trade.PASSWORD, "")]:
            with patch.dict(os.environ, {name: value}):
                self.assertEqual(self.get().status_code, 404, (name, value))
                self.assertEqual(self.preview().status_code, 404, (name, value))
                self.assertEqual(self.post("/live-trade/confirm", {"token": "x"}).status_code, 404)
        self.assertEqual(self.fake.calls, [])

    def test_password_required_and_separate_from_the_balance_page(self):
        response = self.get(headers={})
        self.assertEqual(response.status_code, 401)
        self.assertIn("North Signal live trading", response.headers["WWW-Authenticate"])
        self.assertEqual(self.get(headers=basic("wrong-password-1234567")).status_code, 401)
        with patch.dict(os.environ, {"NORTH_LIVE_VIEW_PASSWORD": "balance-page-password-123"}):
            self.assertEqual(self.get(headers=basic("balance-page-password-123")).status_code, 401)
        with patch.dict(os.environ, {live_trade.PASSWORD: "short"}):
            self.assertEqual(self.get(headers=basic("short")).status_code, 401)
        self.assertEqual(self.fake.calls, [])

    def test_bad_limits_switch_trading_off_by_setting_name(self):
        for name, value in [(live_trade.PRODUCTS, ""), (live_trade.PRODUCTS, "ETH"),
                            (live_trade.PRODUCTS, "ETH-EUR"), (live_trade.MAX_ORDER, "0"),
                            (live_trade.MAX_ORDER, "lots"), (live_trade.MAX_DAY, "-5"),
                            (live_trade.MAX_DAY, "NaN"), (live_trade.MAX_DAY, "")]:
            with patch.dict(os.environ, {name: value}):
                response = self.get()
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 503, (name, value))
                self.assertIn(name, body)
                self.assertEqual(self.preview().status_code, 503)
        self.assertEqual(self.fake.calls, [])

    # The key ---------------------------------------------------------------------------------

    def test_key_that_can_transfer_is_refused(self):
        self.fake.permissions["can_transfer"] = True
        response = self.get()
        self.assertEqual(response.status_code, 403)
        self.assertIn("not Transfer", response.get_data(as_text=True))
        self.assertEqual(self.preview().status_code, 403)
        self.assertEqual(set(self.fake.names()), {"get_api_key_permissions"})

    def test_key_that_cannot_trade_is_refused(self):
        self.fake.permissions["can_trade"] = False
        self.assertEqual(self.get().status_code, 403)
        self.assertEqual(set(self.fake.names()), {"get_api_key_permissions"})

    def test_key_errors_are_not_echoed(self):
        self.fake.raise_on = {"get_api_key_permissions"}
        response = self.get()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("key details", response.get_data(as_text=True))
        self.assertIn("IP allowlist", response.get_data(as_text=True))

    # The page --------------------------------------------------------------------------------

    def test_page_shows_limits_and_counts_only_todays_orders_from_this_page(self):
        self.fake.orders = [page_order("4.97", fees="0.03"),
                            page_order("100", client_order_id="placed-in-the-coinbase-app")]
        response = self.get()
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("ETH-USD, BTC-USD", body)
        self.assertIn("$10.00", body)  # most per order
        self.assertIn("$25.00", body)  # most per day
        self.assertIn("<td>$5.00</td>", body)  # used today: this page's order only
        self.assertIn("<td>$20.00</td>", body)  # left today
        self.assertIn("11:52 AM", body)  # shown in Chicago time
        self.assertNotIn("DOGE", body)  # only the coins on the list and their quote currency
        self.assertIn(">ETH<", body)
        start = dict(self.fake.calls[1][1])["start_date"]
        self.assertEqual(start, live_trade.day_start().strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertIn("form-action 'self'", response.headers["Content-Security-Policy"])
        self.assertNotIn("Educational simulation", body)
        self.assertEqual(self.orders_placed(), [])

    def test_page_warns_while_an_order_is_settling(self):
        self.fake.orders = [page_order("0", status="OPEN")]
        self.assertIn("still settling", self.get().get_data(as_text=True))

    # Preview ---------------------------------------------------------------------------------

    def test_preview_must_come_from_this_site(self):
        for headers in [basic(PASSWORD), {**basic(PASSWORD), "Origin": "https://evil.example"},
                        {**basic(PASSWORD), "Origin": "null"},
                        {**basic(PASSWORD), "Referer": "https://evil.example/live-trade"}]:
            response = self.post("/live-trade/preview",
                                 {"product": "ETH-USD", "side": "BUY", "amount": "5"}, headers)
            self.assertEqual(response.status_code, 403, headers)
        self.assertEqual(self.fake.calls, [])
        referer = {**basic(PASSWORD), "Referer": "http://localhost/live-trade"}
        response = self.post("/live-trade/preview", {"product": "ETH-USD", "side": "BUY", "amount": "5"}, referer)
        self.assertEqual(response.status_code, 200)

    def test_preview_refuses_anything_outside_the_limits(self):
        cases = [
            ({"product": "DOGE-USD", "side": "BUY", "amount": "5"}, 400, "not on your list"),
            ({"product": "ETH-USD", "side": "HOLD", "amount": "5"}, 400, "Buy or Sell"),
            ({"product": "ETH-USD", "side": "BUY", "amount": "10.01"}, 400, "$10.00 per order"),
            ({"product": "ETH-USD", "side": "BUY", "amount": "0"}, 400, "above zero"),
            ({"product": "ETH-USD", "side": "BUY", "amount": "-5"}, 400, "above zero"),
            ({"product": "ETH-USD", "side": "BUY", "amount": "abc"}, 400, "above zero"),
            ({"product": "ETH-USD", "side": "BUY", "amount": "Infinity"}, 400, "above zero"),
        ]
        for data, status, text in cases:
            response = self.post("/live-trade/preview", data)
            self.assertEqual(response.status_code, status, data)
            self.assertIn(text, response.get_data(as_text=True))
            self.assertIn("Nothing was ordered", response.get_data(as_text=True))
        self.assertFalse({"preview_market_order_buy", "preview_market_order_sell"} & set(self.fake.names()))

    def test_preview_refuses_past_the_daily_limit_or_while_an_order_settles(self):
        self.fake.orders = [page_order("20")]
        response = self.preview(amount="5.01")
        self.assertEqual(response.status_code, 400)
        self.assertIn("$5.00 left", response.get_data(as_text=True))
        self.assertEqual(self.preview(amount="5").status_code, 200)  # exactly at the limit is fine
        self.fake.orders.append(page_order("0", status="PENDING"))
        self.assertEqual(self.preview(amount="1").status_code, 409)

    def test_preview_fails_closed_when_order_history_is_unavailable(self):
        self.fake.raise_on = {"list_orders"}
        response = self.preview()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("key details", response.get_data(as_text=True))
        self.assertNotIn("preview_market_order_buy", self.fake.names())

    def test_buy_preview_rounds_down_and_never_orders(self):
        response = self.preview(amount="5.555")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(("preview_market_order_buy", {"product_id": "ETH-USD", "quote_size": "5.55"}),
                      self.fake.calls)
        self.assertIn("Confirm: place this real order", body)
        self.assertIn("$0.0333", body)  # estimated fee keeps its digits
        self.token(response)
        self.assertEqual(self.orders_placed(), [])

    def test_sell_preview_converts_dollars_at_the_best_bid(self):
        response = self.preview(side="SELL", amount="5")
        self.assertEqual(response.status_code, 200)
        self.assertIn(("preview_market_order_sell", {"product_id": "ETH-USD", "base_size": "0.0025"}),
                      self.fake.calls)
        self.assertEqual(self.orders_placed(), [])

    def test_preview_below_coinbase_minimum(self):
        response = self.preview(amount="0.5")
        self.assertEqual(response.status_code, 400)
        self.assertIn("smallest ETH-USD buy is $1.00", response.get_data(as_text=True))
        self.fake.product["base_min_size"] = "0.001"
        response = self.preview(side="SELL", amount="1")
        self.assertEqual(response.status_code, 400)
        self.assertIn("smallest ETH-USD sell is 0.001 ETH", response.get_data(as_text=True))
        self.assertFalse({"preview_market_order_buy", "preview_market_order_sell"} & set(self.fake.names()))

    def test_product_coinbase_is_not_trading(self):
        self.fake.product["trading_disabled"] = True
        response = self.preview()
        self.assertEqual(response.status_code, 400)
        self.assertIn("taking market orders for ETH-USD", response.get_data(as_text=True))

    def test_coinbase_preview_errors_give_no_token(self):
        self.fake.preview["errs"] = ["PREVIEW_INSUFFICIENT_FUND"]
        response = self.preview()
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("insufficient fund", body)
        self.assertNotIn('name="token"', body)
        self.assertEqual(live_trade._pending, {})

    # Confirm ---------------------------------------------------------------------------------

    def test_confirm_places_exactly_one_order_per_preview(self):
        token = self.token(self.preview(amount="5.555"))
        response = self.post("/live-trade/confirm", {"token": token})
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200, body)
        placed = self.orders_placed()
        self.assertEqual(len(placed), 1)
        name, kwargs = placed[0]
        self.assertEqual(name, "market_order_buy")
        self.assertEqual((kwargs["product_id"], kwargs["quote_size"]), ("ETH-USD", "5.55"))
        self.assertTrue(kwargs["client_order_id"].startswith(live_trade.PREFIX))
        self.assertIn("Filled", body)
        self.assertIn("abc-123", body)
        again = self.post("/live-trade/confirm", {"token": token})
        self.assertEqual(again.status_code, 410)
        self.assertIn("first tap may have placed the order", again.get_data(as_text=True))
        self.assertEqual(len(self.orders_placed()), 1)

    def test_an_order_the_list_does_not_show_pauses_new_orders(self):
        self.fake.list_hides_new = True
        response = self.post("/live-trade/confirm", {"token": self.token(self.preview(amount="5"))})
        self.assertEqual(response.status_code, 200)
        self.assertIn("show this order yet", response.get_data(as_text=True))
        self.assertIn("show your last order yet", self.get().get_data(as_text=True).replace("&#39;", "'"))
        refused = self.preview(amount="1")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("daily limit", refused.get_data(as_text=True))
        # Once Coinbase lists it, it counts toward today and orders resume.
        self.fake.orders.append({**page_order("5"), "order_id": "abc-123"})
        self.assertEqual(self.preview(amount="1").status_code, 200)
        self.assertEqual(self.preview(amount="20.01").status_code, 400)  # $5 + $20.01 > $25
        self.assertEqual(len(self.orders_placed()), 1)

    def test_an_order_counts_toward_today_right_after_it_is_placed(self):
        response = self.post("/live-trade/confirm", {"token": self.token(self.preview(amount="10"))})
        self.assertNotIn("show this order yet", response.get_data(as_text=True).replace("&#39;", "'"))
        self.assertEqual(self.preview(amount="10").status_code, 200)
        self.assertEqual(self.preview(amount="15.01").status_code, 400)  # $10 + $15.01 > $25

    def test_confirm_sell_uses_the_previewed_size(self):
        token = self.token(self.preview(side="SELL", amount="5"))
        self.assertEqual(self.post("/live-trade/confirm", {"token": token}).status_code, 200)
        name, kwargs = self.orders_placed()[0]
        self.assertEqual((name, kwargs["base_size"]), ("market_order_sell", "0.0025"))

    def test_unknown_or_expired_preview_places_nothing(self):
        self.assertEqual(self.post("/live-trade/confirm", {"token": "made-up"}).status_code, 410)
        self.assertEqual(self.post("/live-trade/confirm", {}).status_code, 410)
        token = self.token(self.preview())
        live_trade._pending[token]["expires"] = 0
        self.assertEqual(self.post("/live-trade/confirm", {"token": token}).status_code, 410)
        self.assertEqual(self.orders_placed(), [])

    def test_confirm_must_come_from_this_site_and_keeps_the_preview(self):
        token = self.token(self.preview())
        response = self.post("/live-trade/confirm", {"token": token}, basic(PASSWORD))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.orders_placed(), [])
        self.assertIn(token, live_trade._pending)

    def test_confirm_checks_the_limits_again(self):
        token = self.token(self.preview(amount="5"))
        self.fake.orders = [page_order("21")]  # another order landed after the preview
        response = self.post("/live-trade/confirm", {"token": token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("per day", response.get_data(as_text=True))
        token = self.token(self.preview(amount="4"))
        with patch.dict(os.environ, {live_trade.MAX_ORDER: "3"}):  # owner lowered the limit
            self.assertEqual(self.post("/live-trade/confirm", {"token": token}).status_code, 400)
        token = self.token(self.preview(amount="2"))
        with patch.dict(os.environ, {live_trade.SWITCH: "off"}):  # owner switched trading off
            self.assertEqual(self.post("/live-trade/confirm", {"token": token}).status_code, 404)
        self.assertEqual(self.orders_placed(), [])

    def test_two_confirms_at_once_cannot_pass_the_daily_limit_together(self):
        self.fake = RacingCoinbase()
        self.fake.orders = [page_order("10")]  # $15 left of $25: one more $10 order fits, not two
        tokens = [self.token(self.preview(amount="10")) for _ in range(2)]
        codes = []

        def confirm(token):
            response = app.test_client().post(
                "/live-trade/confirm", data={"token": token}, headers={**basic(PASSWORD), **SAME_ORIGIN})
            codes.append(response.status_code)

        threads = [threading.Thread(target=confirm, args=(token,)) for token in tokens]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(codes), [200, 400])
        self.assertEqual(len(self.orders_placed()), 1)

    def test_several_web_processes_switch_trading_off(self):
        several = {"wsgi.multiprocess": True}
        self.assertEqual(self.client.get("/live-trade", environ_overrides=several).status_code, 401)
        response = self.client.get("/live-trade", headers=basic(PASSWORD), environ_overrides=several)
        self.assertEqual(response.status_code, 503)
        self.assertIn("WEB_CONCURRENCY", response.get_data(as_text=True))
        for path, data in [("/live-trade/preview", {"product": "ETH-USD", "side": "BUY", "amount": "5"}),
                           ("/live-trade/confirm", {"token": "x"})]:
            response = self.client.post(path, data=data, headers={**basic(PASSWORD), **SAME_ORIGIN},
                                        environ_overrides=several)
            self.assertEqual(response.status_code, 503, path)
            self.assertIn("Nothing was ordered", response.get_data(as_text=True))
        self.assertEqual(self.fake.calls, [])

    def test_order_call_failure_says_the_outcome_is_unknown(self):
        token = self.token(self.preview())
        self.fake.raise_on = {"market_order_buy"}
        response = self.post("/live-trade/confirm", {"token": token})
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 502)
        self.assertIn("may or may not have been placed", body)
        self.assertNotIn("key details", body)

    def test_coinbase_refusal_is_reported(self):
        token = self.token(self.preview())
        self.fake.placed = {"success": False, "error_response": {
            "error": "INSUFFICIENT_FUND", "message": "Insufficient balance in source account"}}
        response = self.post("/live-trade/confirm", {"token": token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("insufficient balance in source account", response.get_data(as_text=True))

    # Small parts -----------------------------------------------------------------------------

    def test_day_starts_at_midnight_chicago(self):
        winter = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)  # 11 AM CST
        self.assertEqual(live_trade.day_start(winter), datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc))
        summer = datetime(2026, 7, 1, 3, 0, tzinfo=timezone.utc)  # 10 PM CDT on June 30
        self.assertEqual(live_trade.day_start(summer), datetime(2026, 6, 30, 5, 0, tzinfo=timezone.utc))

    def test_money_and_dollar_formats(self):
        for text, value in [("5", "5"), ("$5", "5"), ("1,000", "1000"), (" 5.50 ", "5.50")]:
            self.assertEqual(live_trade.money(text), Decimal(value))
        for text in ["", "0", "-1", "abc", "NaN", "Infinity", "1e999999999"]:
            self.assertIsNone(live_trade.money(text), text)
        self.assertEqual(live_trade.usd("5"), "$5.00")
        self.assertEqual(live_trade.usd("0.5"), "$0.50")
        self.assertEqual(live_trade.usd("0.0333"), "$0.0333")
        self.assertEqual(live_trade.usd("1234.5"), "$1,234.50")

    def test_previews_expire_and_are_capped(self):
        tokens = [live_trade.remember({"n": n}) for n in range(live_trade.MAX_PENDING + 5)]
        self.assertEqual(len(live_trade._pending), live_trade.MAX_PENDING)
        self.assertIsNone(live_trade.take(tokens[0]))
        self.assertEqual(live_trade.take(tokens[-1])["n"], live_trade.MAX_PENDING + 4)
        self.assertIsNone(live_trade.take(tokens[-1]))


class LiveTradeSource(unittest.TestCase):
    def test_only_market_orders_and_no_money_movement(self):
        tree = ast.parse((ROOT / "northsignal" / "live_trade.py").read_text())
        names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        for word in ("transfer", "withdraw", "deposit", "convert", "send", "allocate", "close_position"):
            self.assertFalse([n for n in names if word in n.lower()], word)
        order_calls = {n for n in names if "order" in n.lower()}
        self.assertEqual(order_calls, {
            "list_orders", "get_order", "preview_market_order_buy", "preview_market_order_sell",
            "market_order_buy", "market_order_sell",
        })

    def test_paper_and_live_trading_stay_separate(self):
        imported = set()
        for node in ast.walk(ast.parse((ROOT / "northsignal" / "live_trade.py").read_text())):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        self.assertTrue(imported.isdisjoint({"agent", "backtest", "market", "web"}))
        for name in PAPER_FILES:
            text = (ROOT / name).read_text()
            for marker in ("COINBASE_LIVE_TRADE_", "NORTH_LIVE_TRAD", "live_trade"):
                self.assertNotIn(marker, text, name)


if __name__ == "__main__":
    unittest.main()
