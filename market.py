"""Public Coinbase closes and moving averages for the paper dashboard."""

import time
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request

from agent import MINUTE, PRODUCTS, crossover, positive, public

market = Blueprint("market", __name__)
DISPLAY_MINUTES = 60
LOOKBACKS = {"30": 30, "60": 60, "180": 180}
SLOW_WINDOW = 20
FAST_WINDOW = 5


def candle_volume(row):
    """Accept zero-volume candles and tolerate older or incomplete feed rows."""
    if row is None or row.get("volume") is None:
        return None
    try:
        value = Decimal(str(row["volume"]))
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


def describe_candles(candles, end, minutes=DISPLAY_MINUTES):
    """Keep visible gaps and require the same contiguous recent window as the agent."""
    rows_by_start = {
        int(candle["start"]): candle for candle in candles
        if int(candle["start"]) < end
    }
    starts = range(end - (minutes + SLOW_WINDOW - 1) * MINUTE, end, MINUTE)
    rows = [rows_by_start.get(start) for start in starts]
    prices = [positive(row["close"]) if row is not None else None for row in rows]
    if all(close is None for close in prices[SLOW_WINDOW - 1:]):
        raise ValueError("No chart candles received")

    series = []
    volumes = []
    for i in range(SLOW_WINDOW - 1, len(prices)):
        fast_window = prices[i - FAST_WINDOW + 1:i + 1]
        slow_window = prices[i - SLOW_WINDOW + 1:i + 1]
        fast = sum(fast_window) / FAST_WINDOW if None not in fast_window else None
        slow = sum(slow_window) / SLOW_WINDOW if None not in slow_window else None
        volume = candle_volume(rows[i])
        if volume is not None:
            volumes.append(volume)
        series.append({
            "end": starts[i] + MINUTE,
            "close": str(prices[i]) if prices[i] is not None else None,
            "fast": str(fast) if fast is not None else None,
            "slow": str(slow) if slow is not None else None,
            "volume": str(volume) if volume is not None else None,
        })

    side = relationship = None
    signal_window = prices[-(SLOW_WINDOW + 1):]
    if None not in signal_window:
        side = crossover(signal_window)
        difference = sum(signal_window[-FAST_WINDOW:]) * 4 - sum(signal_window[-SLOW_WINDOW:])
        relationship = "above" if difference > 0 else "below" if difference < 0 else "equal to"
    available = [row for row in rows[-minutes:] if row is not None]
    close_start = positive(available[0]["close"])
    close_end = positive(available[-1]["close"])
    has_range = all("high" in row and "low" in row for row in available)
    stats = {
        "available": len(available),
        "expected": minutes,
        "volume": str(sum(volumes)) if volumes else None,
        "volume_available": len(volumes),
        "high": str(max(positive(row["high"]) for row in available)) if has_range else None,
        "low": str(min(positive(row["low"]) for row in available)) if has_range else None,
        "change": str((close_end - close_start) / close_start * 100) if len(available) > 1 else None,
    }
    return {"end": end, "side": side, "relationship": relationship, "series": series, "stats": stats}


@market.get("/market/<product>")
def market_snapshot(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400

    minutes = LOOKBACKS.get(request.args.get("minutes", str(DISPLAY_MINUTES)))
    if minutes is None:
        return jsonify(error="Choose a 30-, 60-, or 180-minute range."), 400

    end = int(time.time()) // MINUTE * MINUTE
    length = minutes + SLOW_WINDOW
    try:
        response = public(f"/{product}/candles", start=end - length * MINUTE, end=end,
                          granularity="ONE_MINUTE", limit=length + 1)
        snapshot = describe_candles(response["candles"], end, minutes)
    except (OSError, ValueError, KeyError, TypeError):
        return jsonify(error="Coinbase chart data is temporarily unavailable."), 503
    return jsonify(snapshot), 200, {"Cache-Control": "no-store"}
