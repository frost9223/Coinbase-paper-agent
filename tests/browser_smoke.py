"""Exercise the real UI with a disposable database and browser profile."""

import csv
import importlib.util
import json
import logging
import os
import re
import secrets
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_research_chart_touch(browser, origin, errors):
    """The inspected candle must match its plotted coordinate, including touch."""
    with browser.new_context(
        viewport={"width": 320, "height": 700}, is_mobile=True, has_touch=True
    ) as phone:
        phone.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort()
        )
        page = phone.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(origin + "/analytics?source=sample&product=ETH-USD&window=240")
        expect(page.locator(".report-heading")).to_contain_text("Synthetic demo")
        canvas = page.locator("[data-chart] canvas")
        output = page.locator(".chart-axis output")
        points = json.loads(page.locator('[data-chart] script[type="application/json"]').text_content())
        assert len(points) == 240

        def label(index):
            timestamp, price = points[index]
            utc = datetime.fromtimestamp(timestamp + 60, UTC).strftime("%H:%M")
            return f"{utc} UTC · ${price:.2f}"

        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box is not None
        width = canvas.evaluate("(el) => el.clientWidth")
        y = box["y"] + box["height"] / 2
        # Probe exact drawn coordinates, not just whether an output appears.
        for index in (0, 61, 119, 180, 239):
            x = box["x"] + 3 + index / 239 * (width - 57)
            actual_x = canvas.evaluate(
                """(el, x) => {
                    const event = new PointerEvent("pointermove", {clientX: x, pointerType: "mouse"});
                    el.dispatchEvent(event);
                    return event.clientX;
                }""", x
            )
            fraction = min(1, max(0, (actual_x - box["x"] - 3) / (width - 57)))
            expected = min(range(len(points)), key=lambda i: abs(i - fraction * 239))
            expect(output).to_have_text(label(expected))

        # Real touch events must select and retain the endpoint after a finger lifts.
        page.touchscreen.tap(box["x"] + 2, y)
        expect(output).to_have_text(label(0))
        page.touchscreen.tap(box["x"] + width - 53, y)
        expect(output).to_have_text(label(239))

        canvas.focus()
        page.keyboard.press("Home")
        expect(output).to_have_text(label(0))
        page.keyboard.press("ArrowRight")
        expect(output).to_have_text(label(1))
        page.keyboard.press("End")
        expect(output).to_have_text(label(239))



def check_comparison_keyboard_scroll(app, browser, origin, errors):
    """Sample-only comparison tables have a named, explicit keyboard scroll area."""
    with patch.dict(app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=False):
        for width in (320, 390):
            with browser.new_context(
                viewport={"width": width, "height": 844}, is_mobile=True, has_touch=True
            ) as phone:
                phone.route(
                    "**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort()
                )
                page = phone.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                for path, preceding, name in (
                    ("/strategy-lab", page.get_by_role("button", name="Compare strategies"),
                     "Simulated strategy outcomes"),
                    ("/pricing", page.get_by_role("link", name="Join the waitlist", exact=True),
                     "What each plan includes"),
                ):
                    assert page.goto(origin + path).ok
                    region = page.get_by_role("region", name=name, exact=True)
                    expect(region.get_by_role("table", name=name, exact=True)).to_be_visible()
                    # Don't rely on newer Chromium's automatic scroll-container focus.
                    expect(region).to_have_attribute("tabindex", "0")
                    assert region.evaluate("el => el.scrollWidth > el.clientWidth")
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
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


def original_app(directory):
    spec = importlib.util.spec_from_file_location("original_paper_web", Path(directory) / "web.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.app


def export_backup(page):
    with page.expect_download() as download:
        page.locator("#backup-export").click()
    return json.loads(download.value.path().read_text())


def isolated_paper_page(context, origin, paper_row, errors):
    context.set_default_timeout(6000)
    context.expose_function("testPaperRow", paper_row)
    context.add_init_script(path=ROOT / "tests/fixtures/paper_supabase.js")
    # Block the real SDK and all off-site requests, even if the template changes.
    context.route(
        "**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort()
    )
    page = context.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return page


def sign_in_paper(page, origin, email):
    panel = page.locator("#paper-account")
    panel.locator("summary").click()
    panel.get_by_label("Email address").fill(email)
    panel.get_by_role("button", name="Send sign-in link").click()
    expect(panel.get_by_role("status")).to_contain_text("Check your email")
    page.goto(origin + "/paper?code=fixture")
    expect(panel.get_by_role("status")).to_contain_text(f"Signed in as {email}.")


def check_beta_invitation(app, browser, origin, verified_cookies, errors):
    """Keep the Flask access checks in the loop, including after revocation."""
    from live_smoke_local import synthetic_prices
    from northsignal import invitations

    email = "browser@example.invalid"
    feeds = []
    portfolios = []

    def record_feed(request):
        path = urlsplit(request.url).path
        if path.startswith(("/market/", "/quote/", "/signal/")):
            feeds.append(path)

    def restricted(heading):
        expect(page.locator("h1")).to_have_text(heading)
        expect(page.locator("#paper-check, #history, #backup-export")).to_have_count(0)
        assert not feeds, feeds
        for path in ("/quote/BTC-USD", "/market/BTC-USD", "/signal/BTC-USD", "/backtest?run=1"):
            assert phone.request.get(origin + path, max_redirects=0).status == 403, path

    with (
        patch.dict(app.config, BETA_INVITE_ONLY=True, SAMPLE_ONLY=False),
        patch.dict(os.environ, SUPABASE_URL="https://paper.invalid",
                   SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture"),
        patch("web.public", synthetic_prices), patch("agent.public", synthetic_prices),
        patch("market.public", synthetic_prices), patch("backtest.public", synthetic_prices),
        browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True) as phone,
    ):
        page = isolated_paper_page(phone, origin, lambda actor, op, *_: portfolios.append(op), errors)
        page.on("request", record_feed)
        assert page.goto(origin + "/paper").ok
        restricted("Invitation required")
        # A portfolio sign-in alone cannot unlock the simulator, even with the same email.
        sign_in_paper(page, origin, email)
        restricted("Invitation required")
        page.locator("#paper-sign-out").tap()
        expect(page.locator("#paper-account form:not([hidden])")).to_have_count(1)
        for path in ("/analytics", "/strategy-lab"):
            assert page.goto(origin + path).ok
            expect(page.locator(".report-heading")).to_contain_text("Synthetic demo")

        phone.add_cookies(verified_cookies)
        assert page.goto(origin + "/paper").ok
        restricted("Invitation required")
        with patch.dict(app.config, SAMPLE_ONLY=True):
            page.goto(origin + "/account")
            expect(page.get_by_text("Email verified.", exact=True)).to_be_visible()
            with app.app_context():
                code = invitations.issue(email, days=7)
            try:
                page.get_by_label("Invitation code").fill(code)
            except PlaywrightError:
                # A failed fill can include its argument in Playwright's call log.
                raise AssertionError("Could not enter the invitation code") from None
            page.get_by_role("button", name="Accept invitation").tap()
            expect(page.get_by_text("Invitation accepted", exact=False)).to_be_visible()
            assert page.goto(origin + "/paper").ok
            restricted("Paper trading is paused")

        assert page.reload().ok
        page.get_by_role("button", name="Paper Buy", exact=True).tap()
        expect(page.locator("#status")).to_contain_text("Paper buy filled.")
        expect(page.locator("#cash")).to_have_text("$990.00")
        expect(page.locator("#history li")).to_have_count(1)
        assert "/quote/BTC-USD" in feeds
        with app.app_context():
            invitations.revoke(email)
        # The same session loses access, including to the just-used quote.
        assert phone.request.get(origin + "/quote/BTC-USD", max_redirects=0).status == 403
        feeds.clear()
        assert page.reload().ok
        restricted("Invitation required")
        assert not portfolios, portfolios


def check_paper_sync(app, browser, origin, mock_market_data, errors):
    """Run the real account and ledger code against an in-memory Supabase stand-in."""
    rows = {}
    blocked_calls = []

    def paper_row(actor, operation, filters, values):
        # Only the provider rows are shared. Each profile has its own auth and IndexedDB.
        if app.config["SAMPLE_ONLY"]:
            blocked_calls.append("paper_portfolios " + operation)
            return None
        row = rows.get(actor)
        if operation == "insert":
            assert values["user_id"] == actor and row is None
            rows[actor] = {"portfolios": values["portfolios"], "revision": 1}
        else:
            assert filters["user_id"] == actor
            if operation == "select":
                return row
            assert operation == "update" and row is not None
            assert filters["revision"] == row["revision"]
            assert values["revision"] == row["revision"] + 1
            rows[actor] = values
        return {"revision": rows[actor]["revision"]}

    def open_paper(context):
        page = isolated_paper_page(context, origin, paper_row, errors)
        mock_market_data(page)
        page.goto(origin + "/paper")
        return page

    def sign_in(page, email):
        sign_in_paper(page, origin, email)
        if not app.config["SAMPLE_ONLY"]:
            expect(page.locator("#paper-storage-note")).to_contain_text("saved to your account")

    def check_sample_only(page):
        # This tab shares the phone's existing portfolios. Watch for reads as well as writes.
        def block_feed(route):
            blocked_calls.append(urlsplit(route.request.url).path)
            route.abort()

        page.route(re.compile(r"/(market|quote|signal)/"), block_feed)
        page.expose_function("unexpectedAccess", blocked_calls.append)
        page.add_init_script("indexedDB.open = () => window.unexpectedAccess('IndexedDB')")
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        assert page.goto(origin + "/paper").ok
        sign_in(page, "first@example.invalid")
        expect(page.locator("#paper-check, #history, #backup-export")).to_have_count(0)
        # A linked-session logout redirects back here with this one-shot marker.
        page.context.add_cookies([{"name": "north_signed_out", "value": "1", "url": origin}])
        page.reload()
        expect(page.locator("#paper-account form:not([hidden])")).to_have_count(1)
        assert "north_signed_out" not in page.evaluate("document.cookie")
        sign_in(page, "first@example.invalid")
        page.locator("#paper-sign-out").tap()
        expect(page.locator("#paper-account form:not([hidden])")).to_have_count(1)
        assert page.evaluate("localStorage.getItem('paperEmail')") is None

        for path in ("/analytics", "/strategy-lab"):
            assert page.goto(origin + path).ok
            expect(page.locator(".report-heading")).to_contain_text("Synthetic demo")
        with patch("northsignal.intake.store", return_value="saved") as store:
            assert page.goto(origin + "/pricing").ok
            signup = page.locator("#early-access form")
            signup.get_by_label("Email").fill("sample@example.invalid")
            signup.get_by_role("button").tap()
            expect(page.locator("#early-access [role=status]")).to_contain_text("on the early-access list")
            store.assert_called_once_with("waitlist", {
                "email": "sample@example.invalid", "source": "pricing", "plan": "unsure",
            })
        assert not blocked_calls, blocked_calls

    def check_ledger(page, cash, fills, closed=0):
        expect(page.get_by_role("button", name="Paper Buy", exact=True)).to_be_enabled()
        expect(page.locator("#cash")).to_have_text(cash)
        expect(page.locator("#history li")).to_have_count(fills)
        expect(page.locator("#round-trips li")).to_have_count(closed)

    def buy_on_phone(phone, amount):
        phone.locator("#buy-amount").fill(amount)
        phone.get_by_role("button", name="Paper Buy", exact=True).tap()
        expect(phone.locator("#status")).to_contain_text("Paper buy filled.")

    def sign_out(phone, guest):
        phone.locator("#paper-sign-out").tap()
        expect(phone.locator("#paper-storage-note")).to_contain_text("saved in this browser")
        check_ledger(phone, "$993.00", 1)
        assert export_backup(phone)["portfolios"] == guest

    with (
        patch.dict(
            os.environ, SUPABASE_URL="https://paper.invalid", SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture"
        ),
        browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        ) as mobile,
        browser.new_context() as desktop,
    ):
        phone = open_paper(mobile)
        buy_on_phone(phone, "7")
        check_ledger(phone, "$993.00", 1)
        guest = export_backup(phone)["portfolios"]
        sign_in(phone, "first@example.invalid")
        check_ledger(phone, "$1,000.00", 0)
        buy_on_phone(phone, "10")
        check_ledger(phone, "$990.00", 1)
        opened = export_backup(phone)["portfolios"]

        # A fresh profile must load the open position without copying cookies or local state.
        other = open_paper(desktop)
        check_ledger(other, "$1,000.00", 0)
        sign_in(other, "first@example.invalid")
        check_ledger(other, "$990.00", 1)
        assert export_backup(other)["portfolios"] == opened
        other.locator("#sell-portion").select_option("100")
        other.get_by_role("button", name="Paper Sell", exact=True).click()
        expect(other.locator("#status")).to_contain_text("Paper sell filled.")
        check_ledger(other, "$999.88", 2, 1)
        closed = export_backup(other)["portfolios"]
        assert [trade["side"] for trade in closed["BTC-USD"]["trades"]] == ["BUY", "SELL"]
        assert closed["BTC-USD"]["units"] == 0
        phone.reload()
        check_ledger(phone, "$999.88", 2, 1)
        assert export_backup(phone)["portfolios"] == closed

        # Switching accounts on one device must not replace the guest or first account.
        sign_out(phone, guest)
        sign_in(phone, "second@example.invalid")
        check_ledger(phone, "$1,000.00", 0)
        buy_on_phone(phone, "25")
        phone.reload()
        check_ledger(phone, "$975.00", 1)
        sign_out(phone, guest)

        # The hold must neither load existing positions nor erase them on sign-out.
        other.close()
        phone.goto("about:blank")
        with patch.dict(app.config, SAMPLE_ONLY=True), mobile.new_page() as sample:
            check_sample_only(sample)
        phone.goto(origin + "/paper")
        check_ledger(phone, "$993.00", 1)
        assert export_backup(phone)["portfolios"] == guest
        sign_in(phone, "first@example.invalid")
        check_ledger(phone, "$999.88", 2, 1)
        assert export_backup(phone)["portfolios"] == closed


def check_account_retries(app, browser, origin, errors):
    """A phone user can correct a rejected login and reach email verification."""
    address = "mobile" + "a" * 48 + "@example.invalid"
    with (
        patch.dict(app.config, SAMPLE_ONLY=True, BETA_INVITE_ONLY=True),
        browser.new_context(viewport={"width": 320, "height": 568}, is_mobile=True, has_touch=True) as phone,
    ):
        page = phone.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        email = page.get_by_label("Email", exact=True)
        password = page.get_by_label("Password", exact=True)
        for path, submitted in (("/login", address), ("/register", "mobile@example")):
            assert page.goto(origin + path).ok
            expect(email).to_have_value("")
            email.fill(submitted)
            password.fill("temporary test passphrase")
            page.locator("form button").tap()
            alert = page.get_by_role("alert")
            expect(alert).to_be_focused()
            expect(alert).to_be_in_viewport(ratio=1)
            expect(email).to_have_value(submitted)
            expect(password).to_have_value("")
            page.keyboard.press("Tab")
            expect(email).to_be_focused()

        email.fill(address)
        password.fill("temporary test passphrase")
        page.get_by_role("button", name="Create free account").tap()
        expect(page.get_by_text(address, exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        code = page.get_by_label("Verification code", exact=True)
        code.fill("invalid")
        page.get_by_role("button", name="Verify email", exact=True).tap()
        result = page.get_by_role("status")
        expect(result).to_contain_text("invalid or expired")
        expect(result).to_be_focused()
        expect(result).to_be_in_viewport(ratio=1)
        expect(code).to_have_value("")

        assert page.goto(origin + "/reset-password").ok
        email.fill(address)
        recovery = page.get_by_label("Recovery code", exact=True)
        new_password = page.get_by_label("New password", exact=True)
        recovery.fill("invalid")
        new_password.fill("replacement test passphrase")
        page.get_by_role("button", name="Change password").tap()
        expect(page.get_by_role("alert")).to_be_focused()
        expect(page.get_by_role("alert")).to_be_in_viewport(ratio=1)
        expect(email).to_have_value(address)
        expect(recovery).to_have_value("")
        expect(new_password).to_have_value("")


def check_form_retries(app, browser, origin, errors):
    """A failed signup stays editable. Small-screen visitors can see each result."""
    from northsignal import intake

    def notice(locator, message):
        expect(locator).to_contain_text(message)
        expect(locator).to_be_focused()
        expect(locator).to_be_in_viewport(ratio=1)

    intake.reset_limits()
    phone = {"width": 320, "height": 568}
    address = "retry@example.invalid"
    with (
        patch.dict(app.config, SAMPLE_ONLY=True),
        patch.object(intake, "store", side_effect=["offline", "busy", "saved"] * 2) as store,
        browser.new_context(viewport=phone) as context,
    ):
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        assert page.goto(origin + "/pricing").ok
        section = page.locator("#early-access")
        email = section.get_by_label("Email")
        plan = section.get_by_label("Most interested in")
        join = section.get_by_role("button", name="Join the list")
        email.fill(address)
        plan.select_option("free")
        for message in ("offline", "Lots of sign-ups"):
            join.click()
            notice(section.get_by_role("alert"), message)
            expect(email).to_have_value(address)
            expect(plan).to_have_value("free")
            assert "retry" not in page.url
        join.click()
        notice(section.get_by_role("status"), "on the early-access list")
        expect(email).to_have_value("")
        assert store.call_count == 3
        assert all(call.args == ("waitlist", {"email": address, "plan": "free", "source": "pricing"})
                   for call in store.call_args_list)

        # An interrupted request must not silently resubmit or leave stale success.
        page.route("**/waitlist", lambda route: route.abort())
        email.fill(address)
        plan.select_option("premium")
        join.click()
        notice(section.get_by_role("alert"), "couldn’t confirm")
        expect(email).to_have_value(address)
        expect(plan).to_have_value("premium")
        expect(join).to_be_enabled()
        assert "waitlist=joined" not in page.url and store.call_count == 3

        assert page.goto(origin + "/feedback?page=paper").ok
        note = page.locator("textarea[name=message]")
        note.fill("Testing from a small phone.")
        send = page.get_by_role("button", name="Send feedback")
        for message in ("message is still below", "Try again in a minute"):
            send.click()
            notice(page.get_by_role("alert"), message)
            expect(note).to_have_value("Testing from a small phone.")
        send.click()
        notice(page.locator("#sent-heading"), "Thanks. Your feedback was sent.")
        assert store.call_count == 6

    with (
        patch.dict(app.config, SAMPLE_ONLY=True),
        patch.object(intake, "store", return_value="duplicate") as store,
        browser.new_context(viewport=phone, java_script_enabled=False) as context,
    ):
        page = context.new_page()
        assert page.goto(origin + "/").ok
        section = page.locator("#early-access")
        section.get_by_label("Email").fill(address)
        section.get_by_role("button", name="Join the list").click()
        expect(section.get_by_role("status")).to_contain_text("on the early-access list")
        store.assert_called_once_with("waitlist", {"email": address, "plan": "unsure", "source": "home"})
    intake.reset_limits()


def run(tmp):
    os.environ.update(
        DATABASE_URL=f"sqlite:///{tmp}/browser.sqlite3",
        NORTH_SESSION_SECRET=secrets.token_urlsafe(40),
        NORTH_LOCAL_HTTP="1",
        NORTH_STRIPE_TEST="0",
        NORTH_SAMPLE_ONLY="0",
        NORTH_BETA_INVITE_ONLY="0",
        NORTH_AI_ENABLED="0",
        NORTH_MAIL_MODE="local",
        SUPABASE_URL="",
        SUPABASE_PUBLISHABLE_KEY="",
    )
    from market import describe_candles
    from northsignal.account_mail import deliver_batch
    from northsignal.db import migrate
    from web import app

    app.config["MAIL_DIRECTORY"] = Path(tmp) / "mailbox"
    migrate(app.extensions["north_db"])

    def read_dev_email(subject):
        with app.app_context():
            assert deliver_batch() == 1
        for item in app.config["MAIL_DIRECTORY"].glob("*.eml"):
            content = item.read_text()
            if subject in content:
                return re.search(r"code is ([A-Z2-7-]+)", content).group(1)
        raise AssertionError("Expected local development email")

    original = os.getenv("NORTH_LEGACY_PROJECT")
    active = [original_app(original) if original else app]
    server = make_server("127.0.0.1", 0, lambda env, respond: active[0](env, respond), threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("BROWSER_EXECUTABLE"))
            page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            end = int(time.time()) // 60 * 60

            def chart(route):
                minutes = int(parse_qs(urlsplit(route.request.url).query).get("minutes", ["60"])[0])
                candles = [
                    dict(start=t, open="100", close="100", high="100", low="100", volume="1")
                    for t in range(end - (minutes + 20) * 60, end, 60)
                ]
                route.fulfill(json=describe_candles(candles, end, minutes))

            def mock_market_data(trading_page):
                def price(route):
                    route.fulfill(json=dict(end=end, price="100", side="HOLD"))

                trading_page.route("**/market/**", chart)
                trading_page.route("**/quote/**", price)
                trading_page.route("**/signal/**", price)

            mock_market_data(page)

            # A real trade, exit rules and queued order are saved by the original app at its original URL.
            page.goto(origin + ("/" if original else "/paper"))
            page.get_by_role("button", name="Paper Buy", exact=True).click()
            expect(page.locator("#cash")).to_have_text("$990.00")
            page.locator("#stop-loss").fill("5")
            page.locator("#take-profit").fill("12")
            page.locator("#trailing-stop").fill("3")
            page.locator("#strategy-enabled").uncheck()
            page.get_by_role("button", name="Save strategy settings").click()
            # Older simulator revisions report settings saves in the general status area.
            settings_status = page.locator("#settings-status")
            expect(settings_status if settings_status.count() else page.locator("#status")).to_contain_text(
                "settings saved"
            )
            page.locator(".limit-panel summary").click()
            page.locator("#limit-side").select_option("SELL")
            page.locator("#limit-price").fill("115")
            page.locator("#queue-limit").click()
            expect(page.locator("#pending-limit")).to_contain_text("115")
            before = export_backup(page)
            assert before["portfolios"]["BTC-USD"]["trades"][0]["source"] == "Manual"

            active[0] = app
            page.goto(origin)
            page.get_by_role("link", name="Open paper trading").first.click()
            expect(page.locator("#cash")).to_have_text("$990.00")
            expect(page.locator("#pending-limit")).to_contain_text("115")
            assert export_backup(page)["portfolios"] == before["portfolios"]
            page.locator("#sell-portion").select_option("50")
            page.get_by_role("button", name="Paper Sell", exact=True).click()
            expect(page.locator("#status")).to_contain_text("sell filled")
            changed = export_backup(page)
            assert len(changed["portfolios"]["BTC-USD"]["trades"]) == 2
            page.locator("#backup-file").set_input_files(
                {
                    "name": "original.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(before).encode(),
                }
            )
            expect(page.locator("#backup-status")).to_contain_text("Backup review")
            page.locator("#backup-restore").click()
            expect(page.locator("#backup-status")).to_contain_text("restored")
            assert export_backup(page)["portfolios"] == before["portfolios"]

            page.goto(origin + "/register")
            page.get_by_label("Email").fill("browser@example.invalid")
            page.get_by_label("Password").fill("disposable test passphrase")
            page.get_by_role("button", name="Create free account").click()
            expect(page.get_by_role("heading", name="Your account")).to_be_visible()
            page.get_by_label("Verification code").fill(read_dev_email("Subject: Verify"))
            page.get_by_role("button", name="Verify email", exact=True).click()
            expect(page.get_by_text("Email verified.", exact=True)).to_be_visible()
            old_browser = browser.new_context(storage_state=page.context.storage_state())
            page.get_by_role("button", name="Sign out").click()
            page.goto(origin + "/login")
            page.get_by_role("link", name="Forgot your password?").click()
            page.get_by_label("Email", exact=True).fill("browser@example.invalid")
            page.get_by_role("button", name="Request recovery code").click()
            expect(page.get_by_role("status")).to_be_focused()
            page.get_by_label("Recovery code", exact=True).fill(read_dev_email("Subject: Reset"))
            page.get_by_label("New password").fill("replacement test passphrase")
            page.get_by_role("button", name="Change password").click()
            expect(page.get_by_role("heading", name="Password changed")).to_be_visible()
            other = old_browser.new_page()
            other.goto(origin + "/account")
            expect(other.get_by_role("heading", name="Sign in")).to_be_visible()
            old_browser.close()
            page.get_by_role("link", name="Sign in", exact=True).click()
            page.get_by_label("Email", exact=True).fill("browser@example.invalid")
            page.get_by_label("Password", exact=True).fill("replacement test passphrase")
            page.get_by_role("button", name="Sign in", exact=True).click()
            expect(page.get_by_text("Email verified.", exact=True)).to_be_visible()

            # Carry over the sign-in cookies while keeping the original browser's portfolio isolated.
            signed_in = browser.new_context(viewport={"width": 390, "height": 844})
            signed_in.add_cookies(page.context.cookies(origin))
            trader = signed_in.new_page()
            trader.set_default_timeout(6000)
            trader.on("pageerror", lambda exc: errors.append(str(exc)))
            mock_market_data(trader)
            trader.goto(origin + "/account")
            expect(trader.get_by_text("Email verified.", exact=True)).to_be_visible()
            trader.goto(origin + "/paper")
            expect(trader.locator("#cash")).to_have_text("$1,000.00")
            trader.get_by_role("button", name="Paper Buy", exact=True).click()
            expect(trader.locator("#status")).to_contain_text("Paper buy filled.")
            trader.locator("#sell-portion").select_option("100")
            trader.get_by_role("button", name="Paper Sell", exact=True).click()
            expect(trader.locator("#status")).to_contain_text("Paper sell filled.")
            expect(trader.locator("#history li")).to_have_count(2)
            expect(trader.locator("#round-trips li")).to_have_count(1)
            trader.goto(origin + "/account")
            expect(trader.get_by_text("Email verified.", exact=True)).to_be_visible()
            signed_in.close()

            check_beta_invitation(app, browser, origin, page.context.cookies(origin), errors)
            page.get_by_role("button", name="Sign out").click()
            page.goto(origin + "/paper")
            assert export_backup(page)["portfolios"] == before["portfolios"]

            check_paper_sync(app, browser, origin, mock_market_data, errors)

            for width in (1440, 390, 320):
                page.set_viewport_size({"width": width, "height": 900})
                for path in (
                    "/",
                    "/pricing",
                    "/analytics",
                    "/strategy-lab",
                    "/login",
                    "/forgot-password",
                    "/reset-password",
                    "/paper",
                    "/backtest",
                    "/terms",
                    "/privacy",
                    "/feedback",
                ):
                    assert page.goto(origin + path).ok
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                        width,
                        path,
                    )
                    if path == "/" and width == 1440 and os.getenv("NORTH_SCREENSHOT"):
                        page.screenshot(path=os.environ["NORTH_SCREENSHOT"])
                    expect(page.locator(".ns-disclaimer")).to_contain_text("Paper trading only — not financial advice.")

            # Waitlist and feedback forms on a phone. The Supabase insert is stubbed, so nothing leaves
            # this machine; the stub records exactly what the server would have sent.
            saved = []

            def fake_store(table, row):
                saved.append((table, row))
                return "saved"

            page.set_viewport_size({"width": 390, "height": 844})
            with patch("northsignal.intake.store", side_effect=fake_store):
                page.goto(origin + "/")
                signup = page.locator("#early-access form")
                signup.get_by_label("Email").fill("Browser@Example.com")
                signup.get_by_label("Most interested in").select_option("premium")
                signup.get_by_role("button", name="Join the list").click()
                expect(page.locator("#early-access [role=status]")).to_contain_text("on the early-access list")
                page.goto(origin + "/paper")
                start = page.locator("#start-here")
                expect(start).to_be_visible()
                start.get_by_role("link", name="Tell us how it went").click()
                expect(page.get_by_label("Which part of North Signal?")).to_have_value("paper")
                page.get_by_label("5", exact=True).check()
                page.get_by_label("What worked, what didn’t, what’s missing?").fill("Clear flow on a phone.")
                page.get_by_role("button", name="Send feedback").click()
                expect(page.get_by_role("heading", name="Thanks. Your feedback was sent.")).to_be_visible()
            assert saved == [
                ("waitlist", {"email": "browser@example.com", "plan": "premium", "source": "home"}),
                ("feedback", {"rating": 5, "message": "Clear flow on a phone.", "email": None, "page": "paper"}),
            ], saved
            page.goto(origin + "/paper")
            page.locator("#start-here").get_by_role("button", name="Got it").click()
            expect(page.locator("#start-here")).to_be_hidden()
            page.reload()
            expect(page.get_by_role("button", name="Paper Buy", exact=True)).to_be_enabled()
            expect(page.locator("#start-here")).to_be_hidden()
            assert page.goto(origin + "/no-such-page").status == 404
            expect(page.get_by_role("heading", name="Page not found")).to_be_visible()
            page.set_viewport_size({"width": 1440, "height": 900})
            # Exercise the actual server-side backtest and CSV download without Coinbase.
            from northsignal import analytics

            report = analytics.snapshot("sample", "BTC-USD", 120, analytics.SAMPLE_END)
            with patch("backtest.historical_prices", return_value=report["bars"]) as candles:
                page.goto(origin + "/backtest")
                page.locator("#test-product").select_option("BTC-USD")
                page.locator("#test-interval").select_option("60")
                page.locator("#test-window").select_option("120")
                page.locator("#test-end").fill(
                    datetime.fromtimestamp(analytics.SAMPLE_END, UTC).strftime("%Y-%m-%dT%H:%M")
                )
                page.locator("#test-budget").fill("100")
                page.get_by_role("button", name="Run backtest").click()
                expect(page.locator("#fills-heading")).to_be_visible()
                with page.expect_download() as fills_download:
                    page.get_by_role("link", name="Download fills CSV").click()
                with fills_download.value.path().open(newline="", encoding="utf-8") as exported:
                    rows = list(csv.DictReader(exported))
                assert rows, "Expected fills from the synthetic replay"
                assert all(row["product"] == "BTC-USD" for row in rows)
                assert all(row["side"] in ("BUY", "SELL") for row in rows)
                assert all(row["candle_minutes"] == "1" for row in rows)
                candles.assert_called_once_with("BTC-USD", analytics.SAMPLE_END, 120, "60", 20)

            page.goto(origin + "/strategy-lab")
            page.get_by_label("Trading pair").select_option("ETH-USD")
            page.get_by_label("Window", exact=True).select_option("60")
            page.get_by_role("button", name="Compare strategies").click()
            expect(page.get_by_role("heading", name="ETH-USD report")).to_be_visible()
            expect(page.locator("tbody tr")).to_have_count(4)
            page.goto(origin + "/analytics")
            page.locator("canvas").focus()
            page.keyboard.press("Home")
            expect(page.locator("output")).to_contain_text("UTC")
            check_research_chart_touch(browser, origin, errors)
            check_comparison_keyboard_scroll(app, browser, origin, errors)
            check_form_retries(app, browser, origin, errors)
            check_account_retries(app, browser, origin, errors)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    print(
        "Passed portfolio preservation, manual fills, settings, pending limit, JSON round trip, "
        "account isolation, signed-in paper buy and sell, simulated cross-browser portfolio sync, "
        "invitation acceptance, sample-only precedence and immediate revocation, "
        "sample-only sign-in and portfolio isolation, waitlist retries, no-script fallback, "
        "small-screen account retries and feedback, first-visit guide, "
        "404 page, offline backtest CSV, strategy filters, chart controls and three viewport widths."
    )


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as tmp:
        run(tmp)
