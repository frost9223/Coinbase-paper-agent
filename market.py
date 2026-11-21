"""Public Coinbase closes and moving averages for the paper dashboard."""

import time
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request

from agent import (
    DEFAULT_FAST, DEFAULT_SLOW, MINUTE, PRODUCTS, crossover, parse_strategy_periods, positive, public,
)

market = Blueprint("market", __name__)
DISPLAY_MINUTES = 60
LOOKBACKS = {"30": 30, "60": 60, "180": 180}


def candle_volume(row):
    """Accept zero-volume candles and tolerate older or incomplete feed rows."""
    if row is None or row.get("volume") is None:
        return None
    try:
        value = Decimal(str(row["volume"]))
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


def candle_prices(row, close):
    if row is None:
        return None, None, None

    def price(key):
        try:
            return positive(row[key])
        except (KeyError, ValueError):
            return None

    opening, high, low = (price(key) for key in ("open", "high", "low"))
    if high is None or low is None or not low <= close <= high:
        return None, None, None
    if opening is not None and not low <= opening <= high:
        opening = None
    return opening, high, low


def describe_candles(candles, end, minutes=DISPLAY_MINUTES, fast=DEFAULT_FAST, slow=DEFAULT_SLOW):
    """Keep visible gaps and require the same contiguous recent window as the agent."""
    rows_by_start = {
        int(candle["start"]): candle for candle in candles
        if int(candle["start"]) < end
    }
    starts = range(end - (minutes + slow - 1) * MINUTE, end, MINUTE)
    rows = [rows_by_start.get(start) for start in starts]
    prices = [positive(row["close"]) if row is not None else None for row in rows]
    if all(close is None for close in prices[slow - 1:]):
        raise ValueError("No chart candles received")

    series = []
    volumes = []
    highs = []
    lows = []
    for i in range(slow - 1, len(prices)):
        fast_window = prices[i - fast + 1:i + 1]
        slow_window = prices[i - slow + 1:i + 1]
        fast_average = sum(fast_window) / fast if None not in fast_window else None
        slow_average = sum(slow_window) / slow if None not in slow_window else None
        opening, high, low = candle_prices(rows[i], prices[i])
        if high is not None:
            highs.append(high)
            lows.append(low)
        volume = candle_volume(rows[i])
        if volume is not None:
            volumes.append(volume)
        series.append({
            "end": starts[i] + MINUTE,
            "close": str(prices[i]) if prices[i] is not None else None,
            "open": str(opening) if opening is not None else None,
            "high": str(high) if high is not None else None,
            "low": str(low) if low is not None else None,
            "fast": str(fast_average) if fast_average is not None else None,
            "slow": str(slow_average) if slow_average is not None else None,
            "volume": str(volume) if volume is not None else None,
        })

    side = relationship = None
    signal_window = prices[-(slow + 1):]
    if None not in signal_window:
        side = crossover(signal_window, fast, slow)
        difference = sum(signal_window[-fast:]) * slow - sum(signal_window[-slow:]) * fast
        relationship = "above" if difference > 0 else "below" if difference < 0 else "equal to"
    available = [row for row in rows[-minutes:] if row is not None]
    close_start = positive(available[0]["close"])
    close_end = positive(available[-1]["close"])
    has_range = len(highs) == len(available)
    stats = {
        "available": len(available),
        "expected": minutes,
        "volume": str(sum(volumes)) if volumes else None,
        "volume_available": len(volumes),
        "high": str(max(highs)) if has_range else None,
        "low": str(min(lows)) if has_range else None,
        "change": str((close_end - close_start) / close_start * 100) if len(available) > 1 else None,
    }
    return {
        "end": end,
        "latest_close_end": int(available[-1]["start"]) + MINUTE,
        "side": side,
        "relationship": relationship,
        "fast_period": fast,
        "slow_period": slow,
        "series": series,
        "stats": stats,
    }


@market.get("/market/<product>")
def market_snapshot(product):
    if product not in PRODUCTS:
        return jsonify(error="Choose a listed trading pair."), 400

    minutes = LOOKBACKS.get(request.args.get("minutes", str(DISPLAY_MINUTES)))
    if minutes is None:
        return jsonify(error="Choose a 30-, 60-, or 180-minute range."), 400

    try:
        fast, slow = parse_strategy_periods(request.args.get("fast"), request.args.get("slow"))
    except ValueError as error:
        return jsonify(error=str(error)), 400

    end = int(time.time()) // MINUTE * MINUTE
    length = minutes + slow
    try:
        response = public(f"/{product}/candles", start=end - length * MINUTE, end=end,
                          granularity="ONE_MINUTE", limit=length + 1)
        snapshot = describe_candles(response["candles"], end, minutes, fast, slow)
    except (OSError, ValueError, KeyError, TypeError):
        return jsonify(error="Coinbase chart data is temporarily unavailable."), 503
    return jsonify(snapshot), 200, {"Cache-Control": "no-store"}
