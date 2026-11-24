"""Optional, explicit, metered explanation of precomputed synthetic-candle metrics."""

import json

import requests
from flask import current_app


def explain(report):
    if report.get("source") != "sample":
        raise ValueError("AI explanations require synthetic data.")
    metrics = {k: report[k] for k in ("source", "product", "period", "available", "count")}
    for key in ("change", "drawdown", "volatility"):
        metrics[key + "_pct"] = None if report[key] is None else round(float(report[key]), 4)
    response = requests.post(
        "https://api.openai.com/v1/responses",
        timeout=(3, 12),
        headers={"Authorization": "Bearer " + current_app.config["OPENAI_KEY"]},
        json={
            "model": current_app.config["OPENAI_MODEL"],
            "store": False,
            "max_output_tokens": 350,
            "instructions": "Explain the supplied historical candle metrics in two plain-language sentences. "
            "Source sample means synthetic. Drawdown is a peak-to-trough close decline. Volatility is the "
            "sample standard deviation of consecutive one-minute returns. Mention incomplete coverage "
            "if relevant. Never predict prices, advise trades, or imply real earnings.",
            "input": json.dumps(metrics),
        },
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "completed":
        raise ValueError("No completed explanation")
    paragraphs = [
        item["text"]
        for part in payload.get("output", [])
        if part.get("type") == "message"
        for item in part.get("content", [])
        if item.get("type") == "output_text" and item.get("text")
    ]
    if not paragraphs:
        raise ValueError("No explanation returned")
    return "\n".join(paragraphs)[:2400]
