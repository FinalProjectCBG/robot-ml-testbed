"""Persist verified accounts and their signup requests. No login material is stored."""
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .plugin_ui import RequestError


class Accounts:
    def __init__(self, state_dir, offline_demo):
        directory = Path(state_dir)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / ("demo.sqlite3" if offline_demo else "accounts.sqlite3")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                username TEXT NOT NULL, email TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'applicant', requested_at REAL, reason TEXT,
                window_start REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                UNIQUE (issuer, subject)
            )""")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def identify(self, issuer, subject, username, email):
        with self.connect() as db:
            db.execute("""INSERT INTO accounts (issuer, subject, username, email)
                          VALUES (?,?,?,?) ON CONFLICT (issuer, subject) DO NOTHING""",
                       (issuer, subject, username, email))
            account = db.execute("SELECT * FROM accounts WHERE issuer=? AND subject=?", (issuer, subject)).fetchone()
            if account["email"] != email:
                raise RequestError(403, "Ask an admin to review your changed email.")
            return account

    def get(self, account_id):
        with self.connect() as db:
            account = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            if account is None:
                raise RequestError(401, "Sign in again.")
            return account

    def request_access(self, account_id, data, now):
        with self.connect() as db:
            counted = db.execute("""UPDATE accounts SET
                                    attempts=CASE WHEN window_start<=? THEN 1 ELSE attempts+1 END,
                                    window_start=CASE WHEN window_start<=? THEN ? ELSE window_start END
                                    WHERE id=? AND (window_start<=? OR attempts<10)""",
                                 (now - 60, now - 60, now, account_id, now - 60))
            if counted.rowcount != 1:
                raise RequestError(429, "Too many requests. Try again in a minute.")
        reason = data.get("reason")
        if set(data) != {"reason"} or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise RequestError(400, "Give a short reason of up to 500 characters.")
        with self.connect() as db:
            updated = db.execute("""UPDATE accounts SET status='pending', requested_at=?, reason=?
                                    WHERE id=? AND status='applicant'""", (now, reason.strip(), account_id))
            if updated.rowcount != 1:
                raise RequestError(409, "This account already has a request.")
