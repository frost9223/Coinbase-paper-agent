"""Invitation schema checks on disposable SQLite and PostgreSQL databases."""
import sqlalchemy as sa

from northsignal.db import accounts, beta_invitations, identity_links, migrate
from test_platform import PlatformCase


class BetaStorageTests(PlatformCase):
    start_revision = "0003_identity_links"

    def test_upgrade_preserves_existing_accounts_and_does_not_enroll_them(self):
        with self.db.begin() as conn:
            conn.execute(accounts.insert().values(
                id="a" * 32, email="member@example.invalid", password_hash="fixture",
                verified_at=1, session_version=4, premium_until=4102444800))
            conn.execute(identity_links.insert().values(
                account_id="a" * 32, issuer="fixture", subject="subject"))
            account = conn.execute(sa.select(accounts)).one()
            link = conn.execute(sa.select(identity_links)).one()
        migrate(self.db)
        with self.db.connect() as conn:
            self.assertEqual(conn.execute(sa.select(accounts)).one(), account)
            self.assertEqual(conn.execute(sa.select(identity_links)).one(), link)
            self.assertEqual(conn.execute(sa.select(beta_invitations)).all(), [])
            self.assertEqual({c["name"] for c in sa.inspect(conn).get_columns("beta_invitations")}, {
                "email_digest", "code_digest", "issued_at", "expires_at",
                "account_id", "accepted_at", "revoked_at",
            })

    def test_only_one_grant_per_account_and_one_row_per_email(self):
        migrate(self.db)
        with self.db.begin() as conn:
            if self.db.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.execute(accounts.insert().values(
                id="a" * 32, email="member@example.invalid", password_hash="fixture"))
            pending = beta_invitations.insert().values(code_digest="f" * 64, issued_at=1, expires_at=100)
            conn.execute(pending.values(email_digest="1" * 64))
            conn.execute(pending.values(email_digest="2" * 64))
            with self.assertRaises(sa.exc.IntegrityError), conn.begin_nested():
                conn.execute(pending.values(email_digest="1" * 64))
            grant = beta_invitations.update().values(code_digest=None, accepted_at=2)
            with self.assertRaises(sa.exc.IntegrityError), conn.begin_nested():
                conn.execute(grant.where(beta_invitations.c.email_digest == "1" * 64).values(account_id="z" * 32))
            grant = grant.values(account_id="a" * 32)
            conn.execute(grant.where(beta_invitations.c.email_digest == "1" * 64))
            with self.assertRaises(sa.exc.IntegrityError), conn.begin_nested():
                conn.execute(grant.where(beta_invitations.c.email_digest == "2" * 64))
