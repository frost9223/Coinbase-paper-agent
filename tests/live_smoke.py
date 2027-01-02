"""Run the guest paper-trading flow end to end against a running site.

    python tests/live_smoke.py https://coinbase-paper-agent.onrender.com

It opens /paper in a phone-size browser, confirms the paper-only disclaimer and the
legal pages, checks a price, buys, sells, queues and cancels a limit order, exports a
backup, reloads and opens the feedback form without submitting it. Everything it
trades is simulated and lives in that browser's own storage, so it never signs in,
never needs a secret and never writes to the site's database.

Pass --sample-only to expect NORTH_SAMPLE_ONLY=1 or --invite-only to expect
NORTH_BETA_INVITE_ONLY=1. Use both while invitations are available and trading
is paused. Invitation checks open the account and password recovery forms without
submitting them. Before invitations, add --account-email offline or available
to --sample-only to check the expected recovery pages without requesting a code.
These checks cannot verify delivery to a mailbox. Restricted browser requests are
limited to same-origin guest pages and static assets; redirects, unexpected
requests and WebSockets are blocked. Direct market denial probes are exercised
only by the disposable local fixture, never this hosted check.
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

PHONE = {"width": 390, "height": 844}


class StepFailed(Exception):
    pass


class Report:
    def __init__(self):
        self.rows = []

    @contextmanager
    def step(self, name):
        started = time.monotonic()
        try:
            yield
        except Exception as error:
            detail = " ".join(str(error).split())[:300] or error.__class__.__name__
            self.rows.append((name, "FAIL", time.monotonic() - started, detail))
            raise StepFailed(name) from error
        self.rows.append((name, "PASS", time.monotonic() - started, ""))

    def skip(self, name, detail):
        self.rows.append((name, "SKIP", 0, detail))

    def text(self, origin):
        width = max(len(row[0]) for row in self.rows)
        lines = [f"Live paper-flow check of {origin}"]
        for name, outcome, seconds, detail in self.rows:
            lines.append(f"{outcome}  {name.ljust(width)}  {seconds:6.1f}s  {detail}".rstrip())
        return "\n".join(lines)

    def markdown(self, origin):
        failed = any(row[1] == "FAIL" for row in self.rows)
        skipped = any(row[1] == "SKIP" for row in self.rows)
        result = "FAILED" if failed else "passed (with skipped checks)" if skipped else "passed"
        lines = [
            f"### Live paper-flow check: {result}",
            f"Site: `{origin}`",
            "",
            "| Step | Result | Seconds | Detail |",
            "| --- | --- | ---: | --- |",
        ]
        for name, outcome, seconds, detail in self.rows:
            lines.append(f"| {name} | {outcome} | {seconds:.1f} | {detail.replace('|', '/')} |")
        return "\n".join(lines) + "\n"


def wake(request, origin, patience):
    """Poll /health until the host answers; a sleeping free instance can take a minute."""
    deadline = time.monotonic() + patience
    last = "no answer"
    while True:
        try:
            response = request.get(origin + "/health", timeout=20000, max_redirects=0)
            last = f"HTTP {response.status}"
            if response.ok:
                return
        except PlaywrightError as error:
            last = (str(error).strip().splitlines() or [error.__class__.__name__])[0][:90]
        if time.monotonic() > deadline:
            raise StepFailed(f"/health did not answer within {patience:.0f}s (last: {last})")
        time.sleep(3)


def image_ok(request, origin, path, kind):
    response = request.get(origin + path, timeout=20000, max_redirects=0)
    assert response.ok, f"{path} answered HTTP {response.status}"
    content = response.headers.get("content-type", "")
    assert content.startswith("image/") and kind in content, f"{path} content type was {content!r}"
    assert len(response.body()) > 100, f"{path} was empty"


def export_portfolios(page):
    """Compare saved state without the backup's per-download timestamp."""
    with page.expect_download() as download:
        page.locator("#backup-export").click()
    backup = json.loads(Path(download.value.path()).read_text())
    portfolios = backup.get("portfolios")
    assert isinstance(portfolios, dict) and "BTC-USD" in portfolios, "missing BTC-USD backup"
    return portfolios


def check_legal(report, page, request, origin):
    with report.step("Terms, privacy and the paper-only disclaimer are live"):
        expect(page.locator(".ns-disclaimer")).to_contain_text(
            "Paper trading only — not financial advice.")
        for path, heading in (("/terms", "Terms of Use"), ("/privacy", "Privacy Policy")):
            response = request.get(origin + path, timeout=20000, max_redirects=0)
            assert response.ok, f"{path} answered HTTP {response.status}"
            assert f"<h1>{heading}</h1>" in response.text(), f"{path} is missing its heading"


def check_account_form(page, request, origin, path, button, fields=("Email", "Password")):
    url = origin + path
    response = request.get(url, timeout=20000, max_redirects=0)
    assert response.status == 200, f"{path} answered HTTP {response.status}, expected 200"
    # Render the exact response checked above without a second request or a redirect.
    page.route(url, lambda route: route.fulfill(response=response), times=1)
    page.goto(url)
    form = page.locator('form[method="post"]')
    assert form.locator('input[name="csrf"][value]:not([value=""])').count() == 1, f"{path} missing CSRF token"
    for label in fields:
        field = form.get_by_label(label, exact=True)
        expect(field).to_be_visible()
        expect(field).to_be_editable()
    submit = form.get_by_role("button", name=button, exact=True)
    expect(submit).to_be_visible()
    expect(submit).to_be_enabled()


def check_account_email(page, request, origin, *, offline):
    check_account_form(page, request, origin, "/login", "Sign in")
    forgot = page.get_by_role("link", name="Forgot your password?", exact=True)
    linked = forgot.is_visible() and forgot.get_attribute("href") == "/forgot-password"
    if offline:
        assert not forgot.count() and not page.locator('a[href="/forgot-password"]').count(), (
            "sign-in offers recovery while email should be offline"
        )
    check_account_form(page, request, origin, "/register", "Create free account")
    if offline:
        # Probe with the API client, keeping every browser 5xx a failure.
        for path in ("/forgot-password", "/reset-password"):
            response = request.get(origin + path, timeout=20000, max_redirects=0)
            assert response.status == 503, f"{path} answered HTTP {response.status}, expected 503"
            assert "<p>Account email is temporarily unavailable.</p>" in response.text(), (
                f"{path} did not return the account email notice"
            )
        return
    check_account_form(page, request, origin, "/forgot-password", "Request recovery code",
                       fields=("Email",))
    assert linked, "missing password recovery link"
    link = page.get_by_role("link", name="I already have a code", exact=True)
    assert link.is_visible() and link.get_attribute("href") == "/reset-password", "missing reset link"
    check_account_form(page, request, origin, "/reset-password", "Change password",
                       fields=("Email", "Recovery code", "New password"))


def install_restricted_browser_guard(context, origin, problems):
    """Fail closed before dispatch on every restricted guest browser request."""
    pages = {"/paper", "/pricing", "/analytics", "/strategy-lab", "/login",
             "/register", "/forgot-password", "/reset-password", "/terms", "/privacy",
             "/favicon.ico", "/apple-touch-icon.png"}
    allowed_queries = {"", "source=sample"}

    def guest_get_only(route):
        req = route.request
        url = urllib.parse.urlsplit(req.url)
        same_origin = f"{url.scheme}://{url.netloc}" == origin
        # Only data-free page queries and same-origin static files are expected.
        # Never let a browser request a direct feed, backtest or historical report.
        page = url.path in pages and (
            url.query in allowed_queries if url.path in ("/analytics", "/strategy-lab")
            else not url.query
        )
        static = url.path.startswith("/static/") and "%" not in url.path
        if req.method != "GET" or not same_origin or not (page or static):
            problems.append(f"blocked unexpected guest request {req.method} {url.path}")
            route.abort()
            return
        # Playwright does not re-route every request in a redirect chain.
        # Fetch just this allowed URL, never follow a server redirect.
        try:
            response = route.fetch(max_redirects=0)
            if 300 <= response.status < 400:
                problems.append(f"blocked guest redirect from {url.path}")
                route.abort()
            else:
                route.fulfill(response=response)
        except PlaywrightError:
            problems.append(f"guest request failed for {url.path}")
            route.abort()

    def block_socket(_socket):
        problems.append("blocked unexpected guest WebSocket")
        # No connect_to_server call: Playwright mocks the socket locally.

    context.route("**/*", guest_get_only)
    context.route_web_socket("**/*", block_socket)


def check_comparison_keyboard_scroll(report, page, origin):
    """Use the deployed guest interface, without submitting a form."""
    try:
        with report.step("Narrow comparison tables support keyboard scrolling"):
            for width in (320, 390):
                page.set_viewport_size({"width": width, "height": PHONE["height"]})
                for path, preceding, name in (
                    ("/strategy-lab?source=sample", page.get_by_role("button", name="Compare strategies"),
                     "Simulated strategy outcomes"),
                    ("/pricing", page.get_by_role("link", name="Join the waitlist", exact=True),
                     "What each plan includes"),
                ):
                    assert page.goto(origin + path).ok, (path, width)
                    assert page.evaluate("innerWidth") == width, (path, width, "viewport")
                    if path.startswith("/strategy-lab"):
                        expect(page.locator(".report-heading .tag")).to_have_text("Synthetic demo")
                    region = page.get_by_role("region", name=name, exact=True)
                    expect(region.get_by_role("table", name=name, exact=True)).to_be_visible()
                    expect(region).to_have_attribute("tabindex", "0")
                    assert region.evaluate("el => el.scrollWidth > el.clientWidth"), (path, width, "table overflow")
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (path, width, "document overflow")
                    preceding.focus()
                    page.keyboard.press("Tab")
                    expect(region).to_be_focused()
                    page.keyboard.press("ArrowRight")
                    assert region.evaluate("""el => new Promise(resolve => {
                        const deadline = performance.now() + 1000;
                        function check() {
                            if (el.scrollLeft > 0) resolve(true);
                            else if (performance.now() > deadline) resolve(false);
                            else requestAnimationFrame(check);
                        }
                        check();
                    })"""), (path, width, "ArrowRight must scroll the focused region")
    finally:
        page.set_viewport_size(PHONE)


def check_restricted_guest(report, page, request, origin, *, sample_only, invite_only, account_email, probe_denials):
    heading = "Paper trading is paused" if sample_only else "Invitation required"
    with report.step(f"{heading} and the simulator is absent"):
        assert page.goto(origin + "/paper").status == 200
        simulator = page.locator('#paper-check, [data-pair-summary], script[src*="/paper.js"]')
        assert simulator.count() == 0, "the simulator is still present"
        expect(page.locator("h1")).to_have_text(heading)
        panel = page.get_by_role("region", name="Private beta", exact=True)
        if not invite_only:
            assert panel.count() == 0, "unexpected invitation panel during the pause"
    check_legal(report, page, request, origin)
    if invite_only:
        with report.step("Private beta sign-in, registration and password recovery forms are available"):
            assert panel.count() == 1, "the invitation panel is missing"
            expect(panel).to_be_visible()
            if sample_only:
                expect(panel.get_by_role("heading", name="Invitation required")).to_be_visible()
            for label, path in (("Sign in to North Signal", "/login"), ("Create an account", "/register")):
                link = panel.get_by_role("link", name=label, exact=True)
                expect(link).to_be_visible()
                expect(link).to_have_attribute("href", path)
            check_account_email(page, request, origin, offline=False)
    elif account_email != "auto":
        offline = account_email == "offline"
        with report.step("Account email is offline" if offline else "Account email forms are available"):
            check_account_email(page, request, origin, offline=offline)
    with report.step("Pricing shows the waitlist without submitting it"):
        assert page.goto(origin + "/pricing").status == 200
        signup = page.locator("#early-access form")
        expect(signup.get_by_label("Email")).to_be_visible()
        expect(signup.get_by_role("button", name="Join the list")).to_be_enabled()
    with report.step("Analytics and Strategy Lab show synthetic reports"):
        for path in ("/analytics", "/strategy-lab"):
            assert page.goto(origin + path).status == 200
            expect(page.locator(".report-heading .tag")).to_have_text("Synthetic demo")
    if sample_only:
        check_comparison_keyboard_scroll(report, page, origin)
    denial_step = "Market feeds, backtests and Coinbase reports refuse direct access"
    if probe_denials:
        with report.step(denial_step):
            for path in (
                "/quote/BTC-USD", "/signal/BTC-USD", "/market/BTC-USD", "/backtest?run=1",
                "/analytics?source=coinbase", "/strategy-lab?source=coinbase",
            ):
                response = request.get(origin + path, timeout=20000, max_redirects=0)
                assert response.status == 403, f"{path} answered HTTP {response.status}, expected 403"
    else:
        report.skip(denial_step, "Hosted check: active market probes are not sent; require separate authorization.")


def run(origin, patience, executable, screenshot, *, sample_only=False, invite_only=False,
        account_email="auto", probe_denials=False):
    if not __debug__:
        raise RuntimeError("Live checks require Python assertions")
    if account_email != "auto" and (
        account_email not in {"offline", "available"} or not sample_only or invite_only
    ):
        raise ValueError("Account email checks require sample-only mode with invitations off")
    if probe_denials and (
        not (sample_only or invite_only) or urllib.parse.urlsplit(origin).hostname != "127.0.0.1"
    ):
        raise ValueError("Market denial probes are only for the disposable local fixture")
    report = Report()
    problems = []
    with sync_playwright() as pw:
        request = pw.request.new_context()
        browser = pw.chromium.launch(executable_path=executable or None)
        context = browser.new_context(
            viewport=PHONE, is_mobile=True, has_touch=True, accept_downloads=True,
            service_workers="block" if sample_only or invite_only else "allow",
        )
        if sample_only or invite_only:
            install_restricted_browser_guard(context, origin, problems)
        page = context.new_page()
        page.set_default_timeout(45000)
        seen = []

        def note(response):
            path = urllib.parse.urlsplit(response.url).path
            seen.append((path, response.status))
            if response.status >= 500:
                problems.append(f"HTTP {response.status} for {path}")

        def answered(*prefixes):
            return any(path.startswith(prefixes) and status == 200 for path, status in seen)

        page.on("pageerror", lambda error: problems.append(f"page error: {error}"))
        page.on("response", note)
        try:
            with report.step("Site wakes and answers /health"):
                wake(request, origin, patience)
            with report.step("Browser icons are served"):
                image_ok(request, origin, "/favicon.ico", "icon")
                image_ok(request, origin, "/apple-touch-icon.png", "png")
            if sample_only or invite_only:
                check_restricted_guest(report, page, request, origin,
                                       sample_only=sample_only, invite_only=invite_only,
                                       account_email=account_email, probe_denials=probe_denials)
                with report.step("No automatic market requests, page errors or browser HTTP 5xx"):
                    assert not problems, "; ".join(problems[:5])
                return report
            with report.step("Open /paper and the page finishes loading"):
                assert page.goto(origin + "/paper").ok
                expect(page.locator("[data-pair-summary]")).to_have_count(2)
                buy = page.get_by_role("button", name="Paper Buy", exact=True)
                expect(buy).to_be_enabled()
                expect(page.locator("#paper-storage-note")).to_contain_text("saved in this browser")
            check_legal(report, page, request, origin)
            with report.step("Paper check reads the live price and draws the chart"):
                page.get_by_role("button", name="Run paper check", exact=True).click()
                status = page.locator("#status")
                expect(status).not_to_have_text("Checking Coinbase…")
                expect(status).not_to_be_empty()
                for text in ("Market data unavailable", "Check your connection"):
                    expect(status).not_to_contain_text(text)
                expect(page.locator("#price")).not_to_have_text("—")
                assert answered("/market/"), f"no chart data answered 200 (saw {seen[-6:]})"
                assert answered("/signal/", "/quote/"), f"no price answered 200 (saw {seen[-6:]})"
            with report.step("Paper Buy fills and appears in Paper trades"):
                page.get_by_role("button", name="Paper Buy", exact=True).click()
                expect(page.locator("#status")).to_contain_text("Paper buy filled.")
                expect(page.locator("#cash")).to_have_text("$990.00")
                expect(page.locator("#history li")).to_have_count(1)
            with report.step("Paper Sell closes the position into the journal"):
                page.locator("#sell-portion").select_option("100")
                page.get_by_role("button", name="Paper Sell", exact=True).click()
                expect(page.locator("#status")).to_contain_text("Paper sell filled.")
                expect(page.locator("#history li")).to_have_count(2)
                expect(page.locator("#round-trips li")).to_have_count(1)
            with report.step("A limit order can be queued and cancelled"):
                page.locator(".limit-panel summary").click()
                page.locator("#limit-side").select_option("BUY")
                page.locator("#limit-price").fill("1.00")
                page.locator("#queue-limit").click()
                expect(page.locator("#limit-status")).to_contain_text("Paper limit order placed.")
                expect(page.locator("#pending-limit")).not_to_contain_text("No limit order queued")
                page.locator("#cancel-limit").click()
                expect(page.locator("#limit-status")).to_contain_text("Paper limit order canceled.")
                expect(page.locator("#pending-limit")).to_contain_text("No limit order queued")
            with report.step("Backup download holds both trades"):
                saved = export_portfolios(page)
                btc = saved["BTC-USD"]
                trades = btc.get("trades", [])
                assert [t.get("side") for t in trades] == ["BUY", "SELL"], "expected a buy then a sale"
                assert all(t.get("price", 0) > 0 and t.get("units", 0) > 0 for t in trades), "invalid fill"
                assert btc.get("units") == 0, "the position did not close"
                assert btc.get("pendingLimitOrder") is None, "the canceled order was still pending"
            with report.step("A reload keeps the portfolio"):
                before = page.locator("#cash").inner_text()
                page.reload()
                expect(page.get_by_role("button", name="Paper Buy", exact=True)).to_be_enabled()
                expect(page.locator("#cash")).to_have_text(before)
                expect(page.locator("#history li")).to_have_count(2)
                expect(page.locator("#round-trips li")).to_have_count(1)
                expect(page.locator("#pending-limit")).to_contain_text("No limit order queued")
                restored = export_portfolios(page)
                assert restored["BTC-USD"].get("trades") == trades, "BTC-USD trades changed after reload"
                assert restored == saved, "saved portfolio state changed after reload"
            with report.step("Paper trading guide opens the tester feedback form"):
                guide = page.locator("#start-here")
                guide.get_by_role("link", name="Tell us how it went", exact=True).click()
                expect(page.get_by_role("heading", name="Tell us how it went", level=1)).to_be_visible()
                feedback_url = urllib.parse.urlsplit(page.url)
                form_location = f"{feedback_url.scheme}://{feedback_url.netloc}{feedback_url.path}"
                assert form_location == origin + "/feedback", f"feedback link opened {form_location}"
                expect(page.get_by_label("Which part of North Signal?")).to_have_value("paper")
                expect(page.get_by_label("What worked, what didn’t, what’s missing?")).to_be_visible()
            with report.step("No page errors and no HTTP 5xx during the run"):
                assert not problems, "; ".join(problems[:5])
        except StepFailed:
            if screenshot:
                try:
                    page.screenshot(path=screenshot, full_page=True)
                except PlaywrightError:
                    pass
        finally:
            browser.close()
            request.dispose()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="site address, for example https://example.onrender.com")
    parser.add_argument("--sample-only", action="store_true", help="expect NORTH_SAMPLE_ONLY=1")
    parser.add_argument("--invite-only", action="store_true", help="expect NORTH_BETA_INVITE_ONLY=1")
    parser.add_argument("--account-email", choices=("auto", "offline", "available"), default="auto",
                        help="check recovery pages during the sample-only pause before invitations")
    parser.add_argument("--wake-seconds", type=float, default=150,
                        help="how long to wait for a sleeping host (default 150)")
    parser.add_argument("--browser-executable", default=os.environ.get("BROWSER_EXECUTABLE"))
    parser.add_argument("--screenshot", default="live-smoke-failure.png",
                        help="where to save a screenshot if a step fails")
    args = parser.parse_args()
    if args.account_email != "auto" and (not args.sample_only or args.invite_only):
        parser.error("--account-email offline or available requires --sample-only without --invite-only")
    origin = args.origin.rstrip("/")
    if not origin.startswith(("http://", "https://")):
        parser.error("origin must start with http:// or https://")
    report = run(origin, args.wake_seconds, args.browser_executable, args.screenshot,
                 sample_only=args.sample_only, invite_only=args.invite_only, account_email=args.account_email)
    print(report.text(origin))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(report.markdown(origin))
    return 1 if any(row[1] == "FAIL" for row in report.rows) else 0


if __name__ == "__main__":
    sys.exit(main())
