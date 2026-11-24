"""All numerical output comes from candles and the existing backtest engine."""

import math
import time
from datetime import UTC, datetime
from decimal import Decimal
from statistics import stdev

from agent import PRODUCTS
from backtest import FEE, STARTING_CASH, historical_prices, simulate

PERIODS = ((5, 20), (8, 30), (12, 40))
WINDOWS = (60, 120, 240)
STEP = 60
WARMUP = 40
SAMPLE_END = 1735732800  # Fixed illustration, independent of wall clock or market.
BUDGET = Decimal("100")


def sample_candles(product):
    scale = 76000 if product == PRODUCTS[0] else 2800
    phase = 0 if product == PRODUCTS[0] else 1.7

    def close(i):
        value = (
            1
            + 0.00012 * i
            + 0.010 * math.sin(i / 10 + phase)
            + 0.007 * math.cos(i / 22)
            + 0.002 * math.sin(i * 1.8)
        )
        return Decimal(f"{scale * value:.2f}")

    size = max(WINDOWS) + WARMUP
    return tuple((SAMPLE_END - (size - i) * STEP, close(i - 1), close(i)) for i in range(size))


def current_end():
    return (int(time.time()) - STEP) // STEP * STEP


def snapshot(source, product, count, end):
    start = end - count * STEP
    if source == "sample":
        bars = tuple(row for row in sample_candles(product) if row[0] >= start - WARMUP * STEP)
    else:
        bars = historical_prices(product, end, count, str(STEP), WARMUP)
    visible = [(t, o, c) for t, o, c in bars if start <= t < end]
    if len(visible) < 2:
        raise ValueError("Too few completed candles")
    first, last = visible[0][2], visible[-1][2]
    peak, decline = first, Decimal(0)
    returns = []
    for index, (timestamp, _, close) in enumerate(visible):
        peak = max(peak, close)
        decline = max(decline, (peak - close) / peak * 100)
        if index and timestamp == visible[index - 1][0] + STEP:
            returns.append(float((close / visible[index - 1][2] - 1) * 100))
    return dict(
        source=source,
        product=product,
        count=count,
        end=end,
        period=datetime.fromtimestamp(start, UTC).strftime("%Y-%m-%d %H:%M")
        + " to "
        + datetime.fromtimestamp(end, UTC).strftime("%Y-%m-%d %H:%M UTC"),
        bars=bars,
        start=start,
        available=len(visible),
        first=first,
        last=last,
        change=(last / first - 1) * 100,
        drawdown=decline,
        volatility=stdev(returns) if len(returns) > 1 else None,
        points=[[t, float(c)] for t, _, c in visible],
        fee_pct=100 * FEE,
    )


def compare(report):
    rows = []
    for fast, slow in PERIODS:
        result = simulate(
            report["bars"], report["start"], budget=BUDGET, step=STEP, fast=fast, slow=slow
        )
        rows.append(
            dict(
                name=f"SMA {fast} / {slow}",
                equity=result["equity"],
                pnl=result["pnl"],
                change=result["pnl"] / STARTING_CASH * 100,
                drawdown=result["drawdown"],
                fills=result["buys"] + result["sells"],
                wins=result["win_rate"],
            )
        )
    rows.append(
        dict(
            name="Buy and hold",
            equity=result["hold_equity"],
            pnl=result["hold_pnl"],
            change=result["hold_pnl"] / STARTING_CASH * 100,
            drawdown=result["hold_drawdown"],
            fills=1,
            wins=None,
        )
    )
    return rows
