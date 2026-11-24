"""Start a loopback-only SQLite workspace, or grant a local account a short QA preview."""

import argparse
import os
import secrets
import time
from threading import Event, Thread
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument(
        "--preview", metavar="EMAIL", help="grant an existing local account 24 hours of Premium"
    )
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent / "instance"
    directory.mkdir(exist_ok=True, mode=0o700)
    # This helper always targets a development-only DB and disables paid integrations.
    os.environ.update(
        DATABASE_URL=f"sqlite:///{directory / 'development.sqlite3'}",
        NORTH_SESSION_SECRET=secrets.token_urlsafe(48),
        NORTH_LOCAL_HTTP="1",
        NORTH_STRIPE_TEST="0",
        NORTH_AI_ENABLED="0",
        NORTH_MAIL_MODE="local",
        SUPABASE_URL="",
        SUPABASE_PUBLISHABLE_KEY="",
    )
    from northsignal.account_mail import deliver_batch
    from northsignal.db import accounts, migrate
    from web import app

    db = app.extensions["north_db"]
    migrate(db)
    if args.preview:
        with db.begin() as conn:
            result = conn.execute(
                accounts.update()
                .where(accounts.c.email == args.preview.strip().lower())
                .values(preview_until=int(time.time()) + 86400)
            )
        if not result.rowcount:
            parser.exit(1, "Create that account in the local workspace first.\n")
        print("Local Premium preview is available for 24 hours.")
    else:
        stop = Event()

        def deliver_local_mail():
            with app.app_context():
                while not stop.is_set():
                    deliver_batch()
                    stop.wait(1)

        worker = Thread(target=deliver_local_mail, daemon=True)
        worker.start()
        try:
            app.run(host="127.0.0.1", port=args.port, debug=False)
        finally:
            stop.set()
            worker.join(timeout=5)


if __name__ == "__main__":
    main()
