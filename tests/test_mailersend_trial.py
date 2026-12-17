"""Run the no-send rehearsal in a fresh interpreter, even during PostgreSQL QA."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class MailerSendTrialTests(unittest.TestCase):
    def run_trial(self, *args):
        script = Path(__file__).resolve().with_name("mailersend_trial.py")
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
            # Inheriting any of these settings would break the rehearsal.
            env.update(
                TMPDIR=tmp, TMP=tmp, TEMP=tmp, HOME=tmp, PYTHONNOUSERSITE="1",
                DATABASE_URL="invalid", NORTH_DB_SCHEMA="unexpected", NORTH_MAIL_MODE="off",
                NORTH_SESSION_SECRET="", NORTH_SAMPLE_ONLY="0", NORTH_BETA_INVITE_ONLY="1",
                NORTH_STRIPE_TEST="1", MAILERSEND_API_TOKEN="",
            )
            result = subprocess.run(
                [sys.executable, str(script), *args], env=env, cwd=tmp, timeout=30,
                capture_output=True, text=True,
            )
            self.assertEqual(list(Path(tmp).glob("north-trial-*")), [])
            return result

    def test_two_codes_without_credentials_or_network(self):
        result = self.run_trial()
        self.assertEqual(result.returncode, 0, "Offline trial failed")
        # Never include captured worker or application output in a failure report.
        self.assertFalse(result.stderr, "Unexpected error output")
        expected = [
            "Offline trial passed. Verification, password reset and session revocation succeeded.",
            "Two simulated requests. Zero emails sent.",
        ]
        self.assertTrue(result.stdout.splitlines() == expected, "Unexpected trial output")

    def test_refuses_send_options_without_echoing_input(self):
        result = self.run_trial("--send", "unexpected-argument")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout, "Unexpected trial output")
        expected = "Offline trial requires assertions and accepts no arguments."
        self.assertTrue(result.stderr.strip() == expected, "Unexpected error output")
