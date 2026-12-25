"""Waitlist and feedback forms, legal pages, disclaimer, link previews, robots and the 404 page.

Supabase is always mocked. No test makes a real request.
"""
import os
import re
import struct
import unittest
from unittest.mock import MagicMock, patch

import requests
from flask import render_template

from northsignal import intake
from test_platform import PlatformCase
from web import app

SUPABASE = dict(SUPABASE_URL="https://fixture.supabase.co", SUPABASE_PUBLISHABLE_KEY="sb_publishable_fixture")
SAME_SITE = {"Origin": "http://localhost"}
DISCLAIMER = "Paper trading only — not financial advice."


def provider(status=201):
    response = MagicMock(status_code=status, text='{"message":"echo of tester@example.com"}')
    return patch("northsignal.intake.requests.post", return_value=response)


class IntakeCase(PlatformCase):
    def setUp(self):
        super().setUp()
        intake.reset_limits()
        self.addCleanup(intake.reset_limits)
        env = patch.dict(os.environ, SUPABASE)
        env.start()
        self.addCleanup(env.stop)

    def join(self, headers=SAME_SITE, **fields):
        data = dict(email="Tester@Example.com ", plan="premium", source="home") | fields
        return self.c.post("/waitlist", data=data, headers=headers)

    def send(self, headers=SAME_SITE, **fields):
        data = dict(page="paper", rating="4", message="Buying was easy.\r\nSelling too.", email="") | fields
        return self.c.post("/feedback", data=data, headers=headers)


class WaitlistTests(IntakeCase):
    def test_a_sign_up_saves_one_row_and_lands_back_on_its_page(self):
        with provider() as post:
            response = self.join()
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["Location"].endswith("/?waitlist=joined#early-access"))
        self.assertNotIn("Set-Cookie", response.headers)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "https://fixture.supabase.co/rest/v1/waitlist")
        self.assertEqual(post.call_args.kwargs["json"],
                         {"email": "tester@example.com", "plan": "premium", "source": "home"})
        headers = post.call_args.kwargs["headers"]
        self.assertEqual(headers["apikey"], "sb_publishable_fixture")
        self.assertEqual(headers["Prefer"], "return=minimal")
        self.assertNotIn("Authorization", headers)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertTrue(post.call_args.kwargs["timeout"])
        page = self.c.get("/?waitlist=joined")
        self.assertIn("You’re on the early-access list.", page.get_data(as_text=True))

    def test_the_pricing_form_returns_to_pricing(self):
        with provider() as post:
            response = self.join(source="pricing", plan="unsure")
        self.assertTrue(response.headers["Location"].endswith("/pricing?waitlist=joined#early-access"))
        self.assertEqual(post.call_args.kwargs["json"]["source"], "pricing")

    def test_a_repeat_sign_up_gets_the_same_answer(self):
        with provider(409):
            response = self.join()
        self.assertTrue(response.headers["Location"].endswith("waitlist=joined#early-access"))

    def test_input_the_form_never_sends_saves_nothing(self):
        for fields in (dict(email="not-an-email"), dict(email="two@at@example.com"), dict(email=""),
                       dict(email="tester@exämple.com"), dict(email="a" * 250 + "@ex.com"),
                       dict(plan="vip"), dict(source="elsewhere")):
            with self.subTest(fields=fields), provider() as post:
                response = self.join(**fields)
                self.assertIn("waitlist=invalid", response.headers["Location"])
                post.assert_not_called()

    def test_a_post_from_another_site_is_refused(self):
        for headers in ({}, {"Origin": "https://elsewhere.example"}, {"Origin": "null"},
                        {"Referer": "https://elsewhere.example/page"}):
            with self.subTest(headers=headers), provider() as post:
                self.assertEqual(self.join(headers=headers).status_code, 403)
                post.assert_not_called()
        with provider() as post:
            self.assertEqual(self.join(headers={"Referer": "http://localhost/pricing"}).status_code, 303)
        post.assert_called_once()

    def test_the_hidden_field_catches_bots_without_saving(self):
        with provider() as post:
            response = self.join(website="https://spam.example")
        self.assertIn("waitlist=joined", response.headers["Location"])
        post.assert_not_called()

    def test_five_sign_ups_per_address_per_ten_minutes(self):
        with provider() as post:
            for number in range(5):
                self.assertIn("joined", self.join(email=f"t{number}@example.com").headers["Location"])
            self.assertIn("waitlist=busy", self.join(email="t5@example.com").headers["Location"])
        self.assertEqual(post.call_count, 5)

    def test_outages_say_offline_and_the_database_guard_says_busy(self):
        cases = ((dict(SUPABASE_URL=""), None, "offline"),
                 (dict(SUPABASE_PUBLISHABLE_KEY="eyJ-legacy-or-secret"), None, "offline"),
                 ({}, requests.ConnectionError("down"), "offline"),
                 ({}, 500, "offline"), ({}, 401, "offline"), ({}, 429, "busy"))
        for env, outcome, code in cases:
            intake.reset_limits()
            with self.subTest(code=code, outcome=outcome), patch.dict(os.environ, env):
                if isinstance(outcome, Exception):
                    with patch("northsignal.intake.requests.post", side_effect=outcome):
                        response = self.join()
                else:
                    with provider(outcome or 201) as post:
                        response = self.join()
                    if outcome is None:
                        post.assert_not_called()
                self.assertIn(f"waitlist={code}", response.headers["Location"])

    def test_provider_bodies_never_reach_the_log(self):
        with provider(500), self.assertLogs(app.logger, "WARNING") as logs:
            self.join()
        self.assertEqual(logs.output, ["WARNING:web:Supabase waitlist insert failed: HTTP 500"])

    def test_status_messages_show_only_known_codes(self):
        for code, text in (("offline", "offline right now"), ("busy", "Lots of sign-ups"),
                           ("invalid", "Enter one valid email address.")):
            with self.subTest(code=code):
                self.assertIn(text, self.c.get(f"/pricing?waitlist={code}").get_data(as_text=True))
        page = self.c.get("/?waitlist=%3Cscript%3E").get_data(as_text=True)
        self.assertNotIn("<script>", page)
        self.assertNotIn('role="alert"', page)


class FeedbackTests(IntakeCase):
    def test_the_form_preselects_the_page_it_came_from(self):
        response = self.c.get("/feedback?page=paper")
        self.assertEqual(response.status_code, 200)
        self.assertIn('<option value="paper" selected>', response.get_data(as_text=True))
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertIn('<option value="other" selected>', self.c.get("/feedback?page=nope").get_data(as_text=True))

    def test_feedback_saves_and_thanks_the_tester(self):
        with provider() as post:
            response = self.send()
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["Location"].endswith("/feedback?sent=1&page=paper"))
        self.assertEqual(post.call_args.args[0], "https://fixture.supabase.co/rest/v1/feedback")
        self.assertEqual(post.call_args.kwargs["json"], {
            "rating": 4, "message": "Buying was easy.\nSelling too.", "email": None, "page": "paper"})
        thanks = self.c.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Your feedback was sent.", thanks)
        self.assertNotIn("<textarea", thanks)

    def test_rating_and_email_are_optional_and_cleaned(self):
        with provider() as post:
            self.send(rating="", email=" Tester@Example.COM ", page="strategy-lab")
        self.assertEqual(post.call_args.kwargs["json"], {
            "rating": None, "message": "Buying was easy.\nSelling too.",
            "email": "tester@example.com", "page": "strategy-lab"})
        with provider() as post:
            self.send(page="not-a-page")
        self.assertEqual(post.call_args.kwargs["json"]["page"], "other")

    def test_problems_are_explained_and_the_message_is_kept(self):
        for fields, text in ((dict(message="  "), "Write a few words"),
                             (dict(rating="9"), "rating from 1 to 5"),
                             (dict(email="nope"), "Check the email address"),
                             (dict(message="x" * 2001), "under 2,000 characters")):
            with self.subTest(fields=fields), provider() as post:
                response = self.send(**fields)
                self.assertEqual(response.status_code, 400)
                body = response.get_data(as_text=True)
                self.assertIn(text, body)
                post.assert_not_called()
                if "message" not in fields:
                    self.assertIn("Buying was easy.", body)
        # 2,000 characters with Windows line breaks still fit: each break counts once.
        with provider() as post:
            self.assertEqual(self.send(message="ab\r\n" * 666 + "ab").status_code, 303)
        self.assertEqual(len(post.call_args.kwargs["json"]["message"]), 2000)

    def test_an_outage_keeps_the_message_for_another_try(self):
        with patch("northsignal.intake.requests.post", side_effect=requests.Timeout("slow")):
            response = self.send()
        self.assertEqual(response.status_code, 503)
        body = response.get_data(as_text=True)
        self.assertIn("can’t be saved right now", body)
        self.assertIn("Buying was easy.", body)
        with provider(429):
            self.assertEqual(self.send().status_code, 429)

    def test_cross_site_posts_bots_and_floods_are_stopped(self):
        with provider() as post:
            self.assertEqual(self.send(headers={}).status_code, 403)
            self.assertIn("sent=1", self.send(website="x").headers["Location"])
            post.assert_not_called()
            for _ in range(5):
                self.assertEqual(self.send().status_code, 303)
            self.assertEqual(self.send().status_code, 429)
        self.assertEqual(post.call_count, 5)

    def test_forms_work_while_the_account_database_is_down(self):
        broken = MagicMock()
        broken.connect.side_effect = broken.begin.side_effect = AssertionError("the forms never use it")
        with self.c.session_transaction() as session:
            session["account_id"] = "someone"  # a signed-in browser would normally trigger a lookup
        with patch.dict(app.extensions, north_db=broken):
            with provider():
                self.assertEqual(self.send().status_code, 303)
                self.assertEqual(self.join().status_code, 303)
                self.assertEqual(self.c.get("/feedback").status_code, 200)


class SitePageTests(PlatformCase):
    PUBLIC = ("/", "/pricing", "/terms", "/privacy", "/feedback", "/paper", "/backtest",
              "/analytics", "/strategy-lab", "/login")

    def test_every_public_page_shows_the_disclaimer_and_legal_links(self):
        for path in self.PUBLIC:
            with self.subTest(path=path):
                response = self.c.get(path)
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                self.assertIn(DISCLAIMER, body)
                self.assertIn("not affiliated with Coinbase", body)
                for link in ('href="/terms"', 'href="/privacy"', 'href="/feedback"'):
                    self.assertIn(link, body)

    def test_live_pages_never_show_the_paper_only_banner(self):
        for name in ("live.html", "live_trade.html"):
            with self.subTest(template=name), app.test_request_context("/"):
                from flask import g
                g.account = None
                html = render_template(name, rows=[], message="Settings missing.", mode="message",
                                       limits=None, products=[], preview=None, result=None)
                self.assertNotIn('class="ns-disclaimer"', html)
                self.assertNotIn(DISCLAIMER, html)
                visible = html[html.index("<body>"):]
                self.assertNotIn("simulated", visible.lower())

    def test_legal_pages_cover_the_essentials(self):
        terms = self.c.get("/terms").get_data(as_text=True)
        for text in ("Paper trading only", "Not financial advice", "not affiliated with",
                     "Limitation of liability", "Effective December 17, 2026", "Keep your code private"):
            self.assertIn(text.lower(), terms.lower())
        privacy = self.c.get("/privacy").get_data(as_text=True)
        for text in ("Early-access list", "Feedback", "don’t sell", "Supabase", "Render", "jsDelivr",
                     "never the password itself", "Beta invitations", "clear the code hash"):
            self.assertIn(text, privacy)

    def test_paper_page_is_branded_and_guides_first_visits(self):
        body = self.c.get("/paper").get_data(as_text=True)
        self.assertIn("<title>Paper trading · North Signal</title>", body)
        self.assertNotIn("Coinbase Paper Trading", body)
        self.assertRegex(body, r'<section id="start-here"[^>]* hidden>')
        self.assertIn("/static/start-here.js", body)
        self.assertIn('href="/feedback?page=paper"', body)
        self.assertNotIn("Historical backtest · Coinbase Paper Trading", self.c.get("/backtest").get_data(as_text=True))

    def test_home_explains_the_product_and_pricing_compares_plans(self):
        home = self.c.get("/").get_data(as_text=True)
        for text in ("How it works", "Start with $1,000", "Does North Signal trade real money?",
                     'id="early-access"', 'name="source" value="home"'):
            self.assertIn(text, home)
        pricing = self.c.get("/pricing").get_data(as_text=True)
        self.assertIn("Compare plans", pricing)
        self.assertEqual(pricing.count('<th scope="row">'), 9)
        self.assertIn("$12.99 / month", pricing)
        self.assertIn('name="source" value="pricing"', pricing)

    def test_pages_share_well_and_stay_out_of_search(self):
        for path in self.PUBLIC:
            with self.subTest(path=path):
                response = self.c.get(path)
                body = response.get_data(as_text=True)
                self.assertEqual(response.headers["X-Robots-Tag"], "noindex, nofollow")
                self.assertIn('<meta name="robots" content="noindex, nofollow">', body)
                description = re.search(r'<meta name="description" content="([^"]+)">', body).group(1)
                self.assertTrue(30 < len(description) <= 200, description)
                self.assertEqual(body.count('property="og:title"'), 1)
                self.assertIn('content="http://localhost/static/og-card.png"', body)
                self.assertIn('property="og:image:alt" content="North Signal AI Analytics', body)
                self.assertIn('rel="icon" href="/static/favicon.ico"', body)
                self.assertIn('rel="icon" href="/static/north-signal.svg"', body)
                self.assertIn('rel="apple-touch-icon" href="/static/apple-touch-icon.png"', body)
                self.assertIn('class="ns-mark" src="/static/north-signal.svg"', body)
        self.assertIn('content="Pricing · North Signal"', self.c.get("/pricing").get_data(as_text=True))
        with patch.dict(app.config, SESSION_COOKIE_SECURE=True):
            self.assertIn('content="https://localhost/paper"', self.c.get("/paper").get_data(as_text=True))
        with patch.dict(app.config, PUBLIC_ORIGIN="https://north.example/"):
            self.assertIn('content="https://north.example/static/og-card.png"', self.c.get("/").get_data(as_text=True))
        card = self.c.get("/static/og-card.png")
        self.assertEqual(card.status_code, 200)
        self.assertEqual(card.data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", card.data[16:24]), (1200, 630))
        card.close()

    def test_robots_keeps_crawlers_off_the_price_feeds_only(self):
        response = self.c.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/plain")
        self.assertNotIn("Set-Cookie", response.headers)
        text = response.get_data(as_text=True)
        for path in ("/signal/", "/quote/", "/market/"):
            self.assertIn(f"Disallow: {path}\n", text)
        self.assertNotIn("live", text)  # never point anyone at the owner-only pages

    def test_missing_pages_share_one_branded_page(self):
        missing = self.c.get("/no-such-page")
        self.assertEqual(missing.status_code, 404)
        body = missing.get_data(as_text=True)
        self.assertIn("Page not found", body)
        self.assertIn(DISCLAIMER, body)
        # A switched-off live page must look exactly like any other missing page.
        switched_off = self.c.get("/live-trade")
        self.assertEqual(switched_off.status_code, 404)
        self.assertEqual(switched_off.get_data(as_text=True).replace("/live-trade", "/no-such-page"), body)
        self.assertEqual(
            {k: v for k, v in switched_off.headers.items() if k != "Content-Length"},
            {k: v for k, v in missing.headers.items() if k != "Content-Length"},
        )


if __name__ == "__main__":
    unittest.main()
