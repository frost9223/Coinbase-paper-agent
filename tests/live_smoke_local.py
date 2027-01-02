"""Exercise the live smoke check with synthetic prices and a feedback topic regression.

Run it where Playwright is installed: python tests/live_smoke_local.py
The live check itself needs no stub; this only keeps it from rotting unseen.
"""

import os
import json
import secrets
import sys
import tempfile
from pathlib import Path
from threading import Thread
from urllib.error import URLError
from unittest.mock import patch

from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

MINUTE = 60


def synthetic_prices(path, **params):
    """Stand in for Coinbase's candle endpoint with a gently moving price."""
    start, end = int(params["start"]), int(params["end"])
    rows = []
    for stamp in range(start // MINUTE * MINUTE, end, MINUTE):
        price = 100 + (stamp // MINUTE) % 5
        rows.append(
            dict(start=stamp, open=str(price), close=str(price), high=str(price + 1),
                 low=str(price - 1), volume="1")
        )
    return {"candles": rows}


def prices_down(path, **params):
    raise URLError("synthetic outage")


def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def check_paused_email(app, run, origin, executable):
    """Distinguish disabled email from an outage without submitting any form."""
    steps = {"offline": "Account email is offline", "available": "Account email forms are available"}
    forms = {"/login", "/register", "/forgot-password", "/reset-password"}
    serve_request = app.wsgi_app
    requests = []

    def record(environ, start_response):
        requests.append((environ["REQUEST_METHOD"], environ["PATH_INFO"]))
        return serve_request(environ, start_response)

    for mode, expected, replacements in (
        ("off", "offline", {}),
        ("local", "available", {}),
        ("off", "available", {}),
        ("local", "offline", {}),
        ("off", "offline", {"account.forgot": lambda: ("Service unavailable", 503)}),
        # Following this redirect would produce the expected offline response.
        ("off", "offline", {"account.reset": lambda: ("", 302, {"Location": "/forgot-password"})}),
    ):
        requests.clear()
        with (
            patch.dict(app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=False, MAIL_MODE=mode),
            patch.dict(app.view_functions, replacements),
            patch.object(app, "wsgi_app", record),
        ):
            report = run(origin, 20, executable, None, sample_only=True, account_email=expected)
        assert all(method == "GET" for method, _ in requests), requests
        if replacements or (mode == "off") != (expected == "offline"):
            failures = [name for name, status, _, _ in report.rows if status == "FAIL"]
            assert failures == [steps[expected]], report.text(origin)
        else:
            assert forms <= {path for _, path in requests}, requests
            assert len(report.rows) == 10 and all(row[1] == "PASS" for row in report.rows), report.text(origin)
            assert steps[expected] in [row[0] for row in report.rows]
    print("PASS  Paused email checks used only GET and rejected mismatches, generic 503s and redirects.")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/live-smoke.sqlite3",
            NORTH_SESSION_SECRET=secrets.token_urlsafe(40),
            NORTH_LOCAL_HTTP="1",
            NORTH_STRIPE_TEST="0",
            NORTH_AI_ENABLED="0",
            NORTH_SAMPLE_ONLY="0",
            NORTH_BETA_INVITE_ONLY="0",
            NORTH_MAIL_MODE="local",
            SUPABASE_URL="",
            SUPABASE_PUBLISHABLE_KEY="",
        )
        import agent
        import backtest
        import live_smoke
        import market
        import web
        from northsignal import intake
        from northsignal.db import migrate

        def run(*args, **kwargs):
            probes = bool(kwargs.get("sample_only") or kwargs.get("invite_only"))
            return live_smoke.run(*args, probe_denials=probes, **kwargs)

        migrate(web.app.extensions["north_db"])
        executable = os.environ.get("BROWSER_EXECUTABLE")
        server, origin = serve(web.app)
        try:
            outcomes = {}
            topics = intake.TOPIC_KEYS
            for label, fake, feedback_topics in (
                ("prices work", synthetic_prices, topics),
                ("prices down", prices_down, topics),
                ("wrong feedback topic", synthetic_prices, topics - {"paper"}),
            ):
                for module in (agent, backtest, market, web):
                    module.public = fake
                with patch.object(intake, "TOPIC_KEYS", feedback_topics):
                    report = run(origin, 20, executable, None)
                print(report.text(origin))
                outcomes[label] = [row[:2] for row in report.rows]

            # A changed price leaves the visible cash and both row counts intact.
            for module in (agent, backtest, market, web):
                module.public = synthetic_prices
            export = live_smoke.export_portfolios
            downloads = 0

            def changed_price(page):
                nonlocal downloads
                portfolios = export(page)
                downloads += 1
                if downloads == 2:
                    portfolios["BTC-USD"]["trades"][0]["price"] += 1
                return portfolios

            with patch.object(live_smoke, "export_portfolios", changed_price):
                changed = run(origin, 20, executable, None)
            failures = [(name, detail) for name, status, _, detail in changed.rows if status == "FAIL"]
            assert downloads == 2 and failures == [
                ("A reload keeps the portfolio", "BTC-USD trades changed after reload")
            ], failures
            print("PASS  A changed fill price with two rows was caught on reload.")

            def malformed_export(page):
                raise json.JSONDecodeError("invalid backup", "not json", 0)

            with patch.object(live_smoke, "export_portfolios", malformed_export):
                malformed = run(origin, 20, executable, None)
            failures = [(name, detail) for name, status, _, detail in malformed.rows if status == "FAIL"]
            assert len(failures) == 1
            assert failures[0][0] == "Backup download holds both trades"
            assert failures[0][1].startswith("invalid backup")
            print("PASS  A malformed backup was reported as a structured step failure.")

            for sample, invite, mail, steps in (
                (True, False, "local", 9), (True, False, "off", 9),
                (False, True, "local", 9), (True, True, "local", 10),
            ):
                with patch.dict(web.app.config, SAMPLE_ONLY=sample, BETA_INVITE_ONLY=invite, MAIL_MODE=mail):
                    report = run(origin, 20, executable, None,
                                            sample_only=sample, invite_only=invite)
                print(report.text(origin))
                assert len(report.rows) == steps and all(row[1] == "PASS" for row in report.rows)

            # Deliberately strip the focus contract while keeping guest content healthy.
            # The live smoke must fail, independently of Chromium's implicit scroll focus.
            source = web.app.jinja_env.loader.get_source
            for filename, caption in (("research.html", "strategy-outcomes-caption"),
                                      ("pricing.html", "plan-comparison-caption")):
                def broken(env, template):
                    text, path, current = source(env, template)
                    if template == filename:
                        label = f'aria-labelledby="{caption}" tabindex="0"'
                        assert label in text
                        text = text.replace(label, f'aria-labelledby="{caption}"')
                    return text, path, current

                web.app.jinja_env.cache.clear()
                try:
                    with (patch.dict(web.app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=False, MAIL_MODE="off"),
                          patch.object(web.app.jinja_env.loader, "get_source", broken)):
                        bad = run(origin, 20, executable, None, sample_only=True)
                    assert [name for name, result, _, _ in bad.rows if result == "FAIL"] == [
                        "Narrow comparison tables support keyboard scrolling"
                    ], bad.text(origin)
                finally:
                    web.app.jinja_env.cache.clear()
            print("PASS  Missing tabindex on either comparison region failed the guest check.")

            check_paused_email(web.app, run, origin, executable)

            for flag in ("sample_only", "invite_only"):
                wrong_mode = run(origin, 20, executable, None, **{flag: True})
                failures = [detail for _, status, _, detail in wrong_mode.rows if status == "FAIL"]
                assert failures == ["the simulator is still present"], failures
                print(f"PASS  The {flag.replace('_', '-')} check rejected an active simulator.")

            # A paused simulator alone cannot prove that invitations are enabled.
            with patch.dict(web.app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=False):
                missing = run(origin, 20, executable, None, sample_only=True, invite_only=True)
            failures = [detail for _, status, _, detail in missing.rows if status == "FAIL"]
            assert failures == ["the invitation panel is missing"], failures
            print("PASS  The combined check caught a missing invitation panel during the pause.")

            with patch.dict(web.app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=True):
                extra = run(origin, 20, executable, None, sample_only=True)
            failures = [detail for _, status, _, detail in extra.rows if status == "FAIL"]
            assert failures == ["unexpected invitation panel during the pause"], failures
            print("PASS  The sample-only check caught unexpectedly enabled invitations.")

            # Links can look correct while the account service is offline.
            with patch.dict(web.app.config, BETA_INVITE_ONLY=True, SECRET_KEY=None):
                offline = run(origin, 20, executable, None, invite_only=True)
            failures = [detail for _, status, _, detail in offline.rows if status == "FAIL"]
            assert failures == ["/login answered HTTP 503, expected 200"], failures
            print("PASS  The invitation check caught unavailable sign-in.")

            # Signing in and registering can both work without account email.
            for sample in (False, True):
                with patch.dict(web.app.config, SAMPLE_ONLY=sample, BETA_INVITE_ONLY=True, MAIL_MODE="off"):
                    no_mail = run(origin, 20, executable, None, sample_only=sample, invite_only=True)
                failures = [detail for _, status, _, detail in no_mail.rows if status == "FAIL"]
                assert failures == ["/forgot-password answered HTTP 503, expected 200"], failures
            print("PASS  Both invitation checks caught disabled account email.")

            for endpoint, path in (("account.register", "/register"), ("account.reset", "/reset-password")):
                with (
                    patch.dict(web.app.config, BETA_INVITE_ONLY=True, SAMPLE_ONLY=True),
                    patch.dict(web.app.view_functions, {endpoint: lambda: ("", 302, {"Location": "/login"})}),
                ):
                    redirect = run(origin, 20, executable, None, sample_only=True, invite_only=True)
                failures = [detail for _, status, _, detail in redirect.rows if status == "FAIL"]
                assert failures == [f"{path} answered HTTP 302, expected 200"], failures
                print(f"PASS  The combined check refused a redirect from {path}.")

            # A restricted browser must block requests before the server sees
            # them, not merely detect a 403 afterward. Hosted-style mode omits
            # the explicit direct probes even when rehearsed on loopback.
            for sample, invite in ((True, False), (False, True)):
                observed = []
                remote_observed = []
                serve_request = web.app.wsgi_app

                def record(environ, start_response):
                    observed.append((environ["REQUEST_METHOD"], environ["PATH_INFO"], environ["QUERY_STRING"]))
                    return serve_request(environ, start_response)

                def remote(environ, start_response):
                    remote_observed.append(environ["PATH_INFO"])
                    start_response("200 OK", [("Content-Type", "text/plain")])
                    return [b"unexpected request"]

                remote_server, remote_origin = serve(remote)
                try:
                    with (
                        patch.dict(web.app.config, SAMPLE_ONLY=sample, BETA_INVITE_ONLY=invite),
                        patch.object(web.app, "wsgi_app", record),
                    ):
                        healthy = live_smoke.run(origin, 20, executable, None,
                                                 sample_only=sample, invite_only=invite)
                        assert len([row for row in healthy.rows if row[1] == "SKIP"]) == 1
                        assert all(row[1] in ("PASS", "SKIP") for row in healthy.rows), healthy.text(origin)
                        assert "passed (with skipped checks)" in healthy.markdown(origin)
                        assert not any(path.startswith(("/quote/", "/market/", "/signal/", "/backtest"))
                                       or "source=coinbase" in query for _, path, query in observed)
                        observed.clear()
                        script = f"""<script>
                        fetch('/quote/BTC-USD').catch(() => {{}});
                        fetch('/analytics?source=coinbase').catch(() => {{}});
                        fetch('/feedback', {{method: 'POST', body: 'fixture'}}).catch(() => {{}});
                        fetch('{remote_origin}/cross-origin-fixture').catch(() => {{}});
                        new WebSocket('{remote_origin.replace("http:", "ws:")}/socket-fixture');
                        </script>"""
                        with patch.object(web, "PAGE", web.PAGE + script):
                            leak = live_smoke.run(origin, 20, executable, None,
                                                  sample_only=sample, invite_only=invite)
                        failures = [detail for _, status, _, detail in leak.rows if status == "FAIL"]
                        assert len(failures) == 1, leak.text(origin)
                        assert "blocked unexpected guest request GET /quote/BTC-USD" in failures[0], failures
                        assert "blocked unexpected guest request GET /analytics" in failures[0], failures
                        assert "blocked unexpected guest request POST /feedback" in failures[0], failures
                        assert "blocked unexpected guest request GET /cross-origin-fixture" in failures[0], failures
                        assert "blocked unexpected guest WebSocket" in failures[0], failures
                        assert not any(path.startswith(("/quote/", "/market/", "/signal/", "/backtest"))
                                       or "source=coinbase" in query or method != "GET"
                                       for method, path, query in observed), observed
                        assert not remote_observed, remote_observed

                        # A permitted asset must not be followed to a forbidden
                        # URL even when an allowed origin issues the redirect.
                        static = web.app.view_functions["static"]
                        def redirect_asset(filename):
                            if filename == "research-chart.js":
                                return "", 302, {"Location": "/market/BTC-USD"}
                            return static(filename=filename)
                        observed.clear()
                        with patch.dict(web.app.view_functions, {"static": redirect_asset}):
                            redirected = live_smoke.run(origin, 20, executable, None,
                                                        sample_only=sample, invite_only=invite)
                        assert any(row[1] == "FAIL" and "blocked guest redirect" in row[3]
                                   for row in redirected.rows), redirected.text(origin)
                        assert not any(path.startswith("/market/") for _, path, _ in observed), observed
                finally:
                    remote_server.shutdown()
                print("PASS  Restricted guest blocked feed, historical query, POST, off-origin, WebSocket and redirect before dispatch.")

            try:
                live_smoke.run("https://example.invalid", 20, executable, None,
                               sample_only=True, probe_denials=True)
            except ValueError:
                pass
            else:
                raise AssertionError("Remote denial probes must be rejected before launching a browser.")
        finally:
            server.shutdown()
    good = outcomes["prices work"]
    assert good and all(result == "PASS" for _, result in good), "the check failed on a healthy site"
    assert len(good) == 12, f"expected 12 steps, saw {len(good)}"
    for label, expected_step in (
        ("prices down", "Paper check reads the live price and draws the chart"),
        ("wrong feedback topic", "Paper trading guide opens the tester feedback form"),
    ):
        failed = [name for name, result in outcomes[label] if result == "FAIL"]
        assert failed == [expected_step], (label, failed)
    print("\nThe live check passes on a healthy site and catches price outages and incorrect feedback topics.")


if __name__ == "__main__":
    main()
