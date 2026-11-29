"""Backtest numbers pinned to hand-worked values (roadmap step 3a).

The expected values in tests/fixtures/backtest_cases.json come from an
independent reference calculation, never from backtest.simulate itself.
"""
import json
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from backtest import simulate
from test_platform import PlatformCase

BASE_T = 1735689600
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TWELVE = Decimal("1e-12")
STARTING_CASH = Decimal("1000")
RULES = ("stop_loss", "take_profit", "trailing_stop", "slippage_bps", "max_loss_percent")


def load_case(name):
    return json.loads((FIXTURES / "backtest_cases.json").read_text())[name]


def run_case(case, **overrides):
    bars = tuple(
        (BASE_T + t, Decimal(str(o)), Decimal(str(c)))
        for t, o, c in zip(case["t"], case["open"], case["close"])
    )
    rules = {key: Decimal(value) for key, value in case["rules"].items() if key in RULES}
    if "cooldown_minutes" in case["rules"]:
        rules["cooldown_minutes"] = int(case["rules"]["cooldown_minutes"])
    rules.update(overrides)
    return simulate(bars, BASE_T + case.get("start", 0), budget=Decimal(case["budget"]), step=60,
                    fast=case["fast"], slow=case["slow"], **rules)


def fill_rows(result):
    return [[int(f["time"].timestamp()) - BASE_T, f["side"], f["reason"], f["price"]]
            for f in result["fills"]]


class BacktestMath(unittest.TestCase):
    cases = {name: case for name, case in
             json.loads((FIXTURES / "backtest_cases.json").read_text()).items() if not name.startswith("_")}

    def test_cases_match_hand_worked_values(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                result = run_case(case)
                expect = case["expect"]
                for key in ("equity", "drawdown", "realized_pnl", "win_rate", "profit_factor",
                            "hold_equity", "hold_drawdown"):
                    if expect[key] is None:
                        self.assertIsNone(result[key], key)
                    else:
                        self.assertEqual(str(result[key].quantize(TWELVE)), expect[key], key)
                self.assertEqual((result["buys"], result["sells"]), (expect["buys"], expect["sells"]))
                expected_fills = [[t, side, reason, Decimal(price)] for t, side, reason, price in expect["fills"]]
                self.assertEqual(fill_rows(result), expected_fills)

    def test_pnl_is_equity_minus_starting_cash(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                result = run_case(case)
                self.assertEqual(result["pnl"], result["equity"] - STARTING_CASH)
                self.assertEqual(result["hold_pnl"], result["hold_equity"] - STARTING_CASH)


class BacktestPageErrors(PlatformCase):
    def test_backtest_page_reports_too_few_candles_without_500(self):
        form = {"window": "120", "budget": "100"}
        with patch("backtest.historical_prices", side_effect=ValueError("No candles in the selected window")):
            response = self.c.post("/backtest", data=form)
        self.assertNotEqual(response.status_code, 500)
        self.assertIn(b"did not return usable candles", response.data)

        with patch("backtest.time.time", return_value=BASE_T + 7200), \
                patch("backtest.historical_prices",
                      return_value=((BASE_T + 7200 - 120 * 60, Decimal("100"), Decimal("100")),)):
            response = self.c.post("/backtest", data=form)
        self.assertNotEqual(response.status_code, 500)


if __name__ == "__main__":
    unittest.main()
