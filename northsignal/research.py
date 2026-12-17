import requests
from flask import Blueprint, abort, current_app, g, render_template, request

from agent import PRODUCTS

from . import access, ai, analytics
from .auth import is_premium, require_csrf
from .db import reserve

pages = Blueprint("research", __name__)
# Shown on both legal pages. Change it whenever either page changes materially.
LEGAL_EFFECTIVE = "December 17, 2026"


@pages.get("/")
def home():
    demo = analytics.snapshot("sample", PRODUCTS[0], 120, analytics.SAMPLE_END)
    return render_template("home.html", report=demo)


@pages.get("/pricing")
def pricing():
    return render_template("pricing.html")


@pages.get("/terms")
def terms():
    return render_template("terms.html", legal_effective=LEGAL_EFFECTIVE)


@pages.get("/privacy")
def privacy():
    return render_template("privacy.html", legal_effective=LEGAL_EFFECTIVE)


def workspace(lab=False, explanation=False):
    args = request.form if explanation else request.args
    source = args.get("source", "sample")
    product = args.get("product", PRODUCTS[0])
    count = args.get("window", "120")
    if (
        source not in {"sample", "coinbase"}
        or product not in PRODUCTS
        or count not in {"60", "120", "240"}
    ):
        abort(400, description="Choose one of the listed sources, pairs and windows.")
    if source == "coinbase":
        refusal = access.market_refusal()
        if refusal is not None:
            return refusal
    if (source == "coinbase" or explanation) and not is_premium():
        return render_template(
            "notice.html",
            title="Premium research",
            message="Open pricing to review Premium access, or explore the sample workspace.",
        ), 403
    end = analytics.SAMPLE_END if source == "sample" else analytics.current_end()
    if explanation:
        require_csrf()
        if source != "sample":
            abort(403, description="AI explanations are available for synthetic data only.")
        cfg = current_app.config
        if not (cfg["AI_ENABLED"] and cfg["OPENAI_KEY"] and cfg["OPENAI_MODEL"]):
            abort(503, description="AI explanations are offline.")
        requested_end = args.get("end", "", type=int)
        if (
            not requested_end
            or requested_end % 60
            or requested_end > end
            or (source == "sample" and requested_end != end)
            or end - requested_end > 3600
        ):
            abort(400, description="Refresh the report to explain a recent window.")
        end = requested_end
    context = dict(
        lab=lab,
        source=source,
        product=product,
        count=int(count),
        products=PRODUCTS,
        windows=analytics.WINDOWS,
        budget=analytics.BUDGET,
    )
    try:
        report = analytics.snapshot(source, product, int(count), end)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        return render_template(
            "research.html",
            **context,
            error="There are too few usable Coinbase candles. Retry or select the sample data.",
        ), 503
    note, status = None, 200
    if explanation:
        if not reserve("ai:" + g.account["id"], 5, 86400) or not reserve("ai:total", 50, 86400):
            note, status = (
                "The daily AI request limit has been reached. Your metrics are available below.",
                429,
            )
        else:
            try:
                context["narrative"] = ai.explain(report)
            except (requests.RequestException, ValueError, KeyError, TypeError):
                note, status = (
                    "The AI provider could not complete this explanation. Your metrics are available below.",
                    503,
                )
    return render_template(
        "research.html",
        **context,
        report=report,
        note=note,
        rows=analytics.compare(report) if lab else None,
    ), status


@pages.get("/analytics")
def metrics():
    return workspace()


@pages.post("/analytics/explain")
def explain():
    return workspace(explanation=True)


@pages.get("/strategy-lab")
def lab():
    return workspace(lab=True)
