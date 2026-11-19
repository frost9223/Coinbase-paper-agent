"""Public Coinbase closes and moving averages for the paper dashboard."""

import time

from flask import Blueprint, jsonify

from agent import MINUTE, PRODUCTS, crossover, positive, public

market = Blueprint("market", __name__)
DISPLAY_MINUTES = 60
SLOW_WINDOW = 20
FAST_WINDOW = 5


def describe_candles(candles, end):
    """Keep visible gaps and require the same contiguous recent window as the agent."""
    time_by_close = {
        int(candle["start"]): positive(candle["close"]) for candle in candles
        if int(candle["start"]) < end
    }
    starts = range(end - (DISPLAY_MINUTES + SLOW_WINDOW - 1) * MINUTE, end, MINUTE)
    prices = [time_by_close.get(start) for start in starts]
    if all(close is None for close in prices[SLOW_WINDOW - 1:]):
        raise ValueError("No chart candles received")

    series = []
    for i in range(SLOW_WINDOW - 1, len(prices)):
        fast_window = prices[i - FAST_WINDOW + 1:i + 1]
        slow_window = prices[i - SLOW_WINDOW + 1:i + 1]
        fast = sum(fast_window) / FAST_WINDOW if None not in fast_window else None
        slow = sum(slow_window) / SLOW_WINDOW if None not in slow_window else None
        series.append({
            "end": starts[i] + MINUTE,
            "close": str(prices[i]) if prices[i] is not None else None,
            "fast": str(fast) if fast is not None else None,
            "slow": str(slow) if slow is not None else None,
        })

    side = relationship = None
    signal_window = prices[-(SLOW_WINDOW + 1):]
    if None not in signal_window:
        side = crossover(signal_window)
        difference = sum(signal_window[-FAST_WINDOW:]) * 4 - sum(signal_window[-SLOW_WINDOW:])
        relationship = "above" if difference > 0 else "below" if difference < 0 else "equal to"
    return {"end": end, "side": side, "relationship": relationship, "series": series}


@market.get("/market/<product>")
def market_snapshot(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400

    end = int(time.time()) // MINUTE * MINUTE
    length = DISPLAY_MINUTES + SLOW_WINDOW
    try:
        response = public(f"/{product}/candles", start=end - length * MINUTE, end=end,
                          granularity="ONE_MINUTE", limit=length + 1)
        snapshot = describe_candles(response["candles"], end)
    except (OSError, ValueError, KeyError, TypeError):
        return jsonify(error="Coinbase chart data is temporarily unavailable."), 503
    return jsonify(snapshot), 200, {"Cache-Control": "no-store"}
