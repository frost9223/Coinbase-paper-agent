"""Opt-in client address handling behind a trusted reverse proxy.

Rate limits key on request.remote_addr. Behind a proxy that is the proxy's own address, so
every visitor would share one bucket. When the operator states how many trusted proxy hops
sit in front of the app, use the entry that many places from the END of X-Forwarded-For.
Proxies append the address they saw, so earlier entries are client-supplied and spoofable.
The default of 0 ignores the header entirely.
"""
from werkzeug.middleware.proxy_fix import ProxyFix

MAX_HOPS = 3


def parse_hops(value):
    text = (value or "").strip()
    if text == "":
        return 0
    if not (text.isascii() and text.isdigit()) or not 0 <= int(text) <= MAX_HOPS:
        raise ValueError(f"NORTH_TRUSTED_PROXY_HOPS must be an integer from 0 to {MAX_HOPS}.")
    return int(text)


def install(app, value):
    hops = parse_hops(value)
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=0, x_host=0, x_port=0, x_prefix=0)
    install_check(app)
    return hops


# TEMPORARY: evidence for choosing NORTH_TRUSTED_PROXY_HOPS. Remove once the setting is decided.
CHECK_LOG_LIMIT = 20


def install_check(app):
    from flask import request

    state = {"logged": 0}

    @app.get("/__proxy-check")
    def proxy_check():
        if state["logged"] < CHECK_LOG_LIMIT:
            state["logged"] += 1
            original = request.environ.get("werkzeug.proxy_fix.orig", {})
            forwarded = request.headers.get("X-Forwarded-For", "")
            app.logger.warning(
                "proxy-check socket_addr=%s remote_addr=%s x_forwarded_for=%r entries=%d",
                original.get("REMOTE_ADDR", request.environ.get("REMOTE_ADDR")),
                request.remote_addr,
                forwarded[:300],
                len([part for part in forwarded.split(",") if part.strip()]),
            )
        return "", 204, {"Cache-Control": "no-store"}
