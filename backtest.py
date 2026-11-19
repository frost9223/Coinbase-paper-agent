"""Compare historical paper strategy results with a buy-and-hold benchmark."""
import time
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache

from flask import Blueprint, render_template, request

from agent import MINUTE, PRODUCTS, crossover, positive, public

backtest = Blueprint("backtest", __name__)
WINDOWS = {"60": "1 hour", "120": "2 hours", "240": "4 hours"}
WARMUP = 20
STARTING_CASH = Decimal("1000")
ORDER_BUDGET = Decimal("10")
FEE = Decimal("0.006")


@lru_cache(maxsize=12)
def historical_prices(product, end, count):
    start = end - (count + WARMUP) * MINUTE
    response = public(f"/{product}/candles", start=start, end=end,
                      granularity="ONE_MINUTE", limit=count + WARMUP + 1)
    candles = {}
    for row in response["candles"]:
        timestamp = int(row["start"])
        if start <= timestamp < end:
            candles[timestamp] = positive(row["open"]), positive(row["close"])
    if not any(timestamp >= end - count * MINUTE for timestamp in candles):
        raise ValueError("No candles in the selected window")
    return tuple((timestamp, *candles[timestamp]) for timestamp in sorted(candles))


def simulate(prices, start):
    cash = STARTING_CASH
    units = Decimal(0)
    first = next(index for index, (timestamp, _, _) in enumerate(prices) if timestamp >= start)
    closes = [close for _, _, close in prices]
    pending = "HOLD"
    buys = sells = 0
    peak = STARTING_CASH
    drawdown = Decimal(0)
    hold_units = ORDER_BUDGET / (prices[first][1] * (1 + FEE))
    hold_cash = STARTING_CASH - ORDER_BUDGET
    hold_peak = STARTING_CASH
    hold_drawdown = Decimal(0)

    previous_timestamp = None
    consecutive = 0
    for index, (timestamp, opened, closed) in enumerate(prices):
        consecutive = consecutive + 1 if previous_timestamp == timestamp - MINUTE else 1
        previous_timestamp = timestamp
        if index < first:
            continue
        if pending == "BUY" and units == 0 and cash >= ORDER_BUDGET:
            cash -= ORDER_BUDGET
            units = ORDER_BUDGET / (opened * (1 + FEE))
            buys += 1
        elif pending == "SELL" and units > 0:
            cash += units * opened * (1 - FEE)
            units = Decimal(0)
            sells += 1

        equity = cash + units * closed
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak * 100)
        hold_equity = hold_cash + hold_units * closed
        hold_peak = max(hold_peak, hold_equity)
        hold_drawdown = max(hold_drawdown, (hold_peak - hold_equity) / hold_peak * 100)
        pending = crossover(closes[index - WARMUP:index + 1]) if consecutive > WARMUP else "HOLD"

    return {
        "candles": len(prices) - first,
        "equity": equity,
        "pnl": equity - STARTING_CASH,
        "drawdown": drawdown,
        "buys": buys,
        "sells": sells,
        "hold_equity": hold_equity,
        "hold_pnl": hold_equity - STARTING_CASH,
        "hold_drawdown": hold_drawdown,
    }


@backtest.route("/backtest", methods=["GET", "POST"])
def index():
    product = request.form.get("product", PRODUCTS[0])
    window = request.form.get("window", "240")
    result = error = period = None
    status = 200

    if request.method == "POST":
        if product not in PRODUCTS or window not in WINDOWS:
            error = "Choose one of the listed pairs and time windows."
            status = 400
        else:
            # Leave a completed minute for Coinbase to publish the most recent candle.
            end = (int(time.time()) // MINUTE - 1) * MINUTE
            count = int(window)
            start = end - count * MINUTE
            try:
                result = simulate(historical_prices(product, end, count), start)
            except (OSError, ValueError, KeyError, TypeError):
                error = "Coinbase did not return usable candles. Try again shortly."
                status = 503
            else:
                period = tuple(datetime.fromtimestamp(t, UTC).strftime("%b %d, %Y %H:%M UTC")
                               for t in (start, end))

    return render_template("backtest.html", products=PRODUCTS, windows=WINDOWS, product=product,
                           window=window, result=result, error=error, period=period), status
