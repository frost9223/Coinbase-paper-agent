"""Owner CLI and single-use beta grants. No mail, remote data or provider calls."""

import hmac
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import sqlalchemy as sa

from northsignal import invitations
from northsignal.db import account_mail, accounts, beta_invitations
from test_platform import PlatformCase
from web import app


class InvitationServiceTests(PlatformCase):
    def setUp(self):
        super().setUp()
        app.config["BETA_INVITE_ONLY"] = True
        self.enterContext(app.app_context())
        self.email = "tester@example.invalid"
        self.account = dict(id="tester", email=self.email, verified_at=1)
        self.other = dict(id="other", email="other@example.invalid", verified_at=1)
        with self.db.begin() as conn:
            for account in (self.account, self.other):
                conn.execute(accounts.insert().values(**account, password_hash="unused"))

    def row(self):
        with self.db.connect() as conn:
            return conn.execute(sa.select(beta_invitations)).one()

    def test_address_and_code_are_distinct_keyed_digests(self):
        self.assertEqual(invitations.status(self.email), "missing")
        code = invitations.issue("  " + self.email.upper() + "  ")
        self.assertTrue(bool(re.fullmatch(r"[A-Z2-9]{4}(-[A-Z2-9]{4}){5}", code)))
        self.assertEqual(invitations.status(self.email), "pending")
        row = self.row()
        self.assertEqual(row.expires_at - row.issued_at, 7 * 86400)
        for kind, value, stored in (("email", self.email, row.email_digest),
                                    ("code", code.replace("-", ""), row.code_digest)):
            message = f"north-beta-v1:{kind}:{value}".encode()
            self.assertTrue(stored == hmac.digest(app.secret_key.encode(), message, "sha256").hex())
        self.assertIsNone(row.account_id)
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(account_mail)), 0)

    def test_only_the_current_verified_mailbox_can_claim_and_use_access(self):
        code = invitations.issue(self.email)
        wrong = [None, self.other, dict(self.account, id="other"), dict(self.account, verified_at=None)]
        for account in wrong:
            self.assertFalse(invitations.redeem(account, code))
        for bad in (None, "", "0" * 24, "A" * 65, "ß" * 12):
            self.assertFalse(invitations.redeem(self.account, bad))
        self.assertTrue(invitations.redeem(self.account, code.lower().replace("-", " ")))
        self.assertIsNone(self.row().code_digest)
        self.assertFalse(invitations.redeem(self.account, code))
        self.assertTrue(invitations.admitted(self.account))
        for account in wrong:
            self.assertFalse(invitations.admitted(account))
        with self.db.begin() as conn:
            conn.execute(accounts.update().where(accounts.c.id == "tester").values(verified_at=None))
        self.assertFalse(invitations.admitted(self.account))

    def test_deadline_expires_unclaimed_codes_but_never_an_active_grant(self):
        with patch("northsignal.invitations.time.time", return_value=1000):
            code = invitations.issue(self.email, days=1)
            other = invitations.issue(self.other["email"], days=1)
        with patch("northsignal.invitations.time.time", return_value=1000 + 86400 - 1):
            self.assertTrue(invitations.redeem(self.account, code))
        with patch("northsignal.invitations.time.time", return_value=1000 + 86400):
            self.assertTrue(invitations.admitted(self.account))
            self.assertEqual(invitations.status(self.email), "active")
            self.assertEqual(invitations.status(self.other["email"]), "expired")
            self.assertFalse(invitations.redeem(self.other, other))

    def test_revocation_and_reissue_always_require_a_new_claim(self):
        self.assertFalse(invitations.revoke(self.email))
        first = invitations.issue(self.email)
        second = invitations.issue(self.email)
        self.assertFalse(invitations.redeem(self.account, first))
        self.assertTrue(invitations.revoke(self.email))
        self.assertFalse(invitations.redeem(self.account, second))
        self.assertTrue(invitations.redeem(self.account, invitations.issue(self.email)))
        with self.assertRaises(invitations.InvitationError):
            invitations.issue(self.email)
        self.assertTrue(invitations.admitted(self.account))
        self.assertTrue(invitations.revoke(self.email))
        self.assertEqual(invitations.status(self.email), "revoked")
        self.assertFalse(invitations.admitted(self.account))
        self.assertFalse(invitations.revoke(self.email))
        fresh = invitations.issue(self.email)
        self.assertFalse(invitations.admitted(self.account))
        self.assertTrue(invitations.redeem(self.account, fresh))

    def test_rotation_invalidates_old_grants_but_permits_a_new_invitation(self):
        self.assertTrue(invitations.redeem(self.account, invitations.issue(self.email)))
        with patch.dict(app.config, SECRET_KEY="different-test-key" * 3):
            self.assertFalse(invitations.admitted(self.account))
            self.assertTrue(invitations.redeem(self.account, invitations.issue(self.email)))
            self.assertTrue(invitations.admitted(self.account))
        self.assertFalse(invitations.admitted(self.account))

    def test_concurrent_claim_has_exactly_one_winner(self):
        code = invitations.issue(self.email)

        def submit(_):
            with app.app_context():
                return invitations.redeem(self.account, code)

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(sum(workers.map(submit, range(8))), 1)
        self.assertTrue(invitations.admitted(self.account))

    def test_unavailable_settings_cannot_issue_claim_or_authorize(self):
        code = invitations.issue(self.email)
        self.assertTrue(invitations.redeem(self.other, invitations.issue(self.other["email"])))
        for settings in (dict(BETA_INVITE_ONLY=False), dict(SECRET_KEY=None)):
            with patch.dict(app.config, **settings), patch("northsignal.invitations.engine") as db:
                for operation in (invitations.issue, invitations.revoke, invitations.status):
                    with self.assertRaises(invitations.InvitationError):
                        operation(self.email)
                self.assertFalse(invitations.redeem(self.account, code))
                self.assertFalse(invitations.admitted(self.other))
                db.assert_not_called()

    def cli(self, *args, email=None, success=True):
        address = email or self.email
        result = app.test_cli_runner().invoke(args=["beta", *args], input=address + "\n")
        self.assertEqual(result.exit_code == 0, success)
        self.assertFalse(address in result.output)
        return result.output

    def test_cli_hides_input_and_only_shows_code_on_issue(self):
        output = self.cli("issue", "--days", "30")
        codes = re.findall(r"[A-Z2-9]{4}(?:-[A-Z2-9]{4}){5}", output)
        self.assertEqual(len(codes), 1)
        self.assertEqual(self.row().expires_at - self.row().issued_at, 30 * 86400)
        self.assertTrue(invitations.redeem(self.account, codes[0]))
        self.assertTrue(self.cli("status").strip().endswith("active"))
        self.assertFalse(codes[0] in self.cli("issue", success=False))
        self.assertFalse(codes[0] in self.cli("revoke"))
        self.assertTrue(self.cli("status").strip().endswith("revoked"))
        self.assertFalse(invitations.admitted(self.account))

    def test_cli_rejects_invalid_inputs_and_redacts_storage_errors(self):
        for days in (0, 31):
            self.cli("issue", "--days", str(days), success=False)
        self.cli("issue", self.email, success=False)
        self.cli("issue", "--days", self.email, success=False)
        self.cli("issue", email="malformed@example.invalid,other@example.invalid", success=False)
        with patch("northsignal.invitations.engine", side_effect=sa.exc.SQLAlchemyError(self.email)):
            for action in ("issue", "status", "revoke"):
                self.assertTrue("storage is unavailable" in self.cli(action, success=False))
        self.assertEqual(invitations.status(self.email), "missing")


if __name__ == "__main__":
    unittest.main()
