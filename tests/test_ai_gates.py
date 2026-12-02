"""AI explanation gates, payload and fallbacks (roadmap step 3d).

The provider is always mocked. No test makes a real request.
"""
import json
import unittest
from unittest.mock import patch

from northsignal import analytics
from test_platform import PlatformCase
from web import app

AI_ON = dict(AI_ENABLED=True, OPENAI_KEY="fixture-key", OPENAI_MODEL="fixture-model")


def completed(text):
    return {"status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


class AiGateTests(PlatformCase):
    def explain(self, **extra):
        data = dict(csrf=self.csrf("/account"), source="sample", end=analytics.SAMPLE_END, **extra)
        return self.c.post("/analytics/explain", data=data)

    def test_not_premium_is_refused_without_call(self):
        self.register()
        app.config.update(AI_ON)
        with patch("northsignal.ai.requests.post") as provider:
            self.assertEqual(self.explain().status_code, 403)
        provider.assert_not_called()

    def test_each_missing_setting_keeps_ai_offline(self):
        self.preview()
        for missing, value in (("AI_ENABLED", False), ("OPENAI_KEY", ""), ("OPENAI_MODEL", "")):
            with self.subTest(missing=missing):
                app.config.update(AI_ON)
                app.config[missing] = value
                with patch("northsignal.ai.requests.post") as provider:
                    self.assertEqual(self.explain().status_code, 503)
                provider.assert_not_called()

    def test_payload_matches_shown_metrics(self):
        self.preview()
        app.config.update(AI_ON)
        report = analytics.snapshot("sample", "ETH-USD", 240, analytics.SAMPLE_END)
        with patch("northsignal.ai.requests.post") as provider:
            provider.return_value.json.return_value = completed("Synthetic ETH observations.")
            response = self.explain(product="ETH-USD", window="240")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Synthetic ETH observations.", response.data)
        self.assertEqual(provider.call_count, 1)
        sent = json.loads(provider.call_args.kwargs["json"]["input"])
        self.assertEqual((sent["source"], sent["product"], sent["count"]), ("sample", "ETH-USD", 240))
        for key in ("change", "drawdown", "volatility"):
            self.assertEqual(sent[key + "_pct"], round(float(report[key]), 4), key)

    def test_per_account_daily_limit_is_five(self):
        self.preview()
        app.config.update(AI_ON)
        with patch("northsignal.ai.requests.post") as provider:
            provider.return_value.json.return_value = completed("Synthetic observations.")
            for _ in range(5):
                self.assertEqual(self.explain().status_code, 200)
            self.assertEqual(self.explain().status_code, 429)
        self.assertEqual(provider.call_count, 5)

    def test_incomplete_and_empty_answers_fall_back(self):
        self.preview()
        app.config.update(AI_ON)
        for name, payload in (("incomplete", {"status": "incomplete"}),
                              ("empty", {"status": "completed", "output": []})):
            with self.subTest(answer=name):
                with patch("northsignal.ai.requests.post") as provider:
                    provider.return_value.json.return_value = payload
                    response = self.explain()
                self.assertEqual(response.status_code, 503)
                self.assertIn(b"Your metrics are available below.", response.data)
                self.assertIn(b"Reading this window", response.data)

    def test_whitespace_only_answer_falls_back_instead_of_rendering_empty(self):
        self.preview()
        app.config.update(AI_ON)
        for text in (" ", "\n\n", " \t\n "):
            with self.subTest(text=repr(text)):
                with patch("northsignal.ai.requests.post") as provider:
                    provider.return_value.json.return_value = completed(text)
                    response = self.explain()
                self.assertEqual(response.status_code, 503)
                self.assertIn(b"Your metrics are available below.", response.data)
                self.assertNotIn(b"AI-generated explanation", response.data)
        # A real answer next to a blank part still shows, unchanged.
        with patch("northsignal.ai.requests.post") as provider:
            provider.return_value.json.return_value = {"status": "completed", "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": "  "},
                            {"type": "output_text", "text": "Synthetic BTC observations."}]}]}
            response = self.explain()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<p>Synthetic BTC observations.</p>", response.data)

    def test_long_answer_is_capped(self):
        self.preview()
        app.config.update(AI_ON)
        with patch("northsignal.ai.requests.post") as provider:
            provider.return_value.json.return_value = completed("x" * 5000)
            response = self.explain()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"x" * 2400, response.data)
        self.assertNotIn(b"x" * 2401, response.data)


if __name__ == "__main__":
    unittest.main()
