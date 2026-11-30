"""Backtest numbers pinned to hand-worked values (roadmap step 3a).

The expected values in tests/fixtures/backtest_cases.json come from an
independent reference calculation, never from backtest.simulate itself.
"""
import json
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import csv
from base64 import b64decode
from io import StringIO

from backtest import fills_csv, simulate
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


WARMUP_CLOSES = (100, 100, 100, 100, 110)


def exit_bars(closes_after_entry):
    """Warm-up (offsets 0-240) that signals BUY, then candle k at 300 + 60k.

    Candle 0 opens at 100, so the entry fills at 100; later opens equal the
    previous close. One flat candle is appended so a final signal can fill.
    """
    bars = [(BASE_T + 60 * i, Decimal(100), Decimal(c)) for i, c in enumerate(WARMUP_CLOSES)]
    previous = Decimal(100)
    closes = [Decimal(str(c)) for c in closes_after_entry]
    for k, close in enumerate(closes):
        bars.append((BASE_T + 300 + 60 * k, Decimal(100) if k == 0 else previous, close))
        previous = close
    bars.append((BASE_T + 300 + 60 * len(closes), previous, previous))
    return tuple(bars)


def run_exit(closes_after_entry, budget="100", **rules):
    return simulate(exit_bars(closes_after_entry), BASE_T, budget=Decimal(budget), step=60, fast=2, slow=3,
                    **{key: Decimal(str(value)) if key != "cooldown_minutes" else value
                       for key, value in rules.items()})


def rule_fills(result):
    return [row for row in fill_rows(result) if row[1] == "SELL" and row[2] != "Crossover"]


class ServerExitBoundaries(unittest.TestCase):
    def test_entry_fills_at_100(self):
        self.assertEqual(fill_rows(run_exit([120, 130]))[0], [300, "BUY", "Crossover", Decimal(100)])

    def test_thresholds_fire_exactly_and_hold_just_short(self):
        # fill_at: the trigger close is candle k (offset 300 + 60k); the exit fills at the next open.
        for name, rules, fires, holds, fill_at in (
            ("Stop loss", {"stop_loss": 5}, [95, 130, 140, 150], [95.01, 130, 140, 150], 360),
            ("Take profit", {"take_profit": 10}, [110, 120, 130], [109.99, 109, 109.5], 360),
            ("Trailing stop", {"trailing_stop": 3}, [110, 106.7, 120, 130], [110, 106.71, 120, 130], 420),
        ):
            with self.subTest(rule=name):
                fired = rule_fills(run_exit(fires, **rules))
                self.assertEqual([row[:3] for row in fired], [[fill_at, "SELL", name]])
                self.assertEqual(rule_fills(run_exit(holds, **rules)), [])

    def test_max_loss_blocks_exactly_at_the_limit(self):
        # $503 at 100 buys exactly 5 units; selling them at 100 returns exactly $497, so cash
        # is exactly 994: a 0.6% loss. At a 0.6% limit the next BUY is skipped; at 0.61% it fills.
        closes = [104, 100, 95, 95, 105]
        self.assertEqual(run_exit(closes, budget="503")["buys"], 2)
        self.assertEqual(run_exit(closes, budget="503", max_loss_percent="0.6")["buys"], 1)
        self.assertEqual(run_exit(closes, budget="503", max_loss_percent="0.61")["buys"], 2)

    def test_max_loss_skips_the_next_buy_past_the_limit(self):
        closes = [80, 70, 70, 70, 80]  # Sell at 80 leaves cash 895.2; then a fresh BUY signal.
        self.assertEqual(run_exit(closes, budget="500")["buys"], 2)
        self.assertEqual(run_exit(closes, budget="500", max_loss_percent=10)["buys"], 1)

    def test_cooldown_boundary(self):
        # The sell fills at offset 360. A BUY signal closing at 600 (+4 min) is skipped;
        # one closing at 660 (+5 min) fills at 660.
        self.assertEqual(run_exit([80, 70, 70, 70, 80])["buys"], 2)
        blocked = run_exit([80, 70, 70, 70, 80], cooldown_minutes=5)
        self.assertEqual(blocked["buys"], 1)
        allowed = run_exit([80, 70, 70, 70, 70, 80], cooldown_minutes=5)
        self.assertEqual(fill_rows(allowed)[-1][:2], [660, "BUY"])


SERVER_RULES = {"stopLoss": "stop_loss", "takeProfit": "take_profit", "trailingStop": "trailing_stop"}


class SharedExitPaths(unittest.TestCase):
    def test_exit_paths_agree_with_shared_fixture(self):
        paths = json.loads((FIXTURES / "exit_paths.json").read_text())
        for name, path in paths.items():
            if name.startswith("_"):
                continue
            with self.subTest(path=name):
                result = run_exit(path["closes_after_entry"],
                                  **{SERVER_RULES[key]: value for key, value in path["rules"].items()})
                sells = [row for row in fill_rows(result) if row[1] == "SELL"]
                exit = next(iter(sells), None)
                # A crossover sell before the rule fires means the path is wrong, not the engine.
                self.assertTrue(exit is None or exit[2] != "Crossover", f"crossover sell came first: {exit}")
                actual = ({"trigger_index": (exit[0] - 360) // 60, "reason": exit[2]} if exit
                          else {"trigger_index": None, "reason": None})
                self.assertEqual(actual, path["expect"])


class BacktestExport(unittest.TestCase):
    def test_fills_csv_matches_simulation(self):
        case = load_case("win_loss_with_gap")
        result = run_case(case)
        text = b64decode(fills_csv(result["fills"], "BTC-USD", 60, 2, 3, Decimal(0))).decode("utf-8")
        header, *rows = list(csv.reader(StringIO(text)))
        self.assertEqual(header, ["timestamp_utc", "product", "candle_minutes", "side", "reason", "units",
                                  "price_usd", "fast_sma_period", "slow_sma_period", "slippage_bps"])
        self.assertEqual(len(rows), 4)
        for row, fill, expected in zip(rows, result["fills"], case["expect"]["fills"]):
            self.assertEqual(row[0], fill["time"].isoformat())
            self.assertEqual((row[1], row[2], row[7], row[8], row[9]), ("BTC-USD", "1", "2", "3", "0"))
            self.assertEqual([row[3], row[4], Decimal(row[6])], [expected[1], expected[2], Decimal(expected[3])])
            self.assertEqual(Decimal(row[5]), fill["units"])


if __name__ == "__main__":
    unittest.main()
