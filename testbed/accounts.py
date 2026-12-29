"""Persist verified accounts and their signup requests. No login material is stored."""
import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .plugin_ui import PLUGIN_ROLES, RequestError


class Accounts:
    def __init__(self, state_dir, offline_demo):
        directory = Path(state_dir)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / ("demo.sqlite3" if offline_demo else "accounts.sqlite3")
        if directory.is_symlink() or self.path.is_symlink():
            raise OSError("Choose a private account directory without symbolic links.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                username TEXT NOT NULL, email TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'applicant', requested_at REAL, reason TEXT,
                window_start REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                UNIQUE (issuer, subject)
            )""")
            # Upgrade existing signup stores without dropping verified identities.
            columns = {column[1] for column in db.execute("PRAGMA table_info(accounts)")}
            for column, definition in (("role", "TEXT"), ("version", "INTEGER NOT NULL DEFAULT 0"),
                                       ("access_changed", "REAL"), ("explanation", "TEXT"),
                                       ("locked", "INTEGER NOT NULL DEFAULT 0"), ("revoked_at", "REAL")):
                if column not in columns:
                    db.execute(f"ALTER TABLE accounts ADD COLUMN {column} {definition}")
            db.execute("""CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY, actor INTEGER, target INTEGER NOT NULL,
                action TEXT NOT NULL, decided_at REAL NOT NULL, note TEXT NOT NULL,
                status TEXT NOT NULL, role TEXT, explanation TEXT
            )""")

    @contextmanager
    def connect(self):
        if self.path.parent.is_symlink() or self.path.is_symlink():
            raise sqlite3.OperationalError("Linked account store")
        with closing(sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def identify(self, issuer, subject, username, email, authenticated):
        with self.connect() as db:
            db.execute("""INSERT INTO accounts (issuer, subject, username, email)
                          VALUES (?,?,?,?) ON CONFLICT (issuer, subject) DO NOTHING""",
                       (issuer, subject, username, email))
            account = db.execute("SELECT * FROM accounts WHERE issuer=? AND subject=?", (issuer, subject)).fetchone()
            if account["revoked_at"] and authenticated <= account["revoked_at"]:
                raise RequestError(403, "Your access changed. Start a new sign-in.")
            if account["email"] != email:
                target = account["id"]
                status = "suspended" if account["status"] == "approved" else account["status"]
                db.execute("UPDATE accounts SET email=? WHERE id=?", (email, target))
                self.record(db, target, target, "email-change", "Verified email changed.",
                            status, account["role"], account["explanation"])
                account = db.execute("SELECT * FROM accounts WHERE id=?", (target,)).fetchone()
            return account

    def store_identity(self):
        """A live replacement can reuse every row number, including the admin's."""
        try:
            info = self.path.stat()
        except OSError:
            return None
        return info.st_dev, info.st_ino

    def valid_access(self, session, account):
        return (account is not None and session.store == self.store_identity()
                and session.identity == (account["issuer"], account["subject"])
                and not account["locked"] and account["revoked_at"] == session.revoked_at
                and (not session.role or (account["status"] == "approved" and session.role == account["role"]
                                          and session.version == account["version"])))

    def checked_account(self, db, session):
        account = db.execute("SELECT * FROM accounts WHERE id=?", (session.account_id,)).fetchone()
        if not self.valid_access(session, account):
            raise RequestError(401, "Your access has changed. Sign in again.")
        return account

    def get(self, session):
        with self.connect() as db:
            return self.checked_account(db, session)

    def access_states(self):
        """One snapshot for revoking visits on other listeners and through the CLI."""
        with self.connect() as db:
            rows = db.execute("SELECT id, issuer, subject, status, role, locked, version, revoked_at FROM accounts")
            return {row["id"]: row for row in rows}

    @contextmanager
    def as_admin(self, session, *, write=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            self.checked_account(db, session)
            if session.role != "admin":
                raise RequestError(403, "Only an admin can do that.")
            yield db

    @staticmethod
    def review_version(row):
        # An opaque revision binds a stale form to the verified identity and
        # request it displayed, even if resubmitted after a fresh sign-in.
        snapshot = [row[key] for key in ("issuer", "subject", "version", "requested_at", "access_changed")]
        return hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()

    def review(self, session):
        with self.as_admin(session) as db:
            accounts = db.execute("""SELECT id,version,username,email,status,requested_at,reason,role,locked,
                                            issuer,subject,access_changed
                                     FROM accounts
                                     WHERE status != 'applicant' OR id IN (SELECT target FROM decisions)
                                     ORDER BY status='pending' DESC, requested_at, id""")
            history = db.execute("""SELECT d.actor AS actor_id, COALESCE(a.username,'Operator') AS actor,
                                           d.target,d.action,d.decided_at,d.note,d.status,d.role,d.explanation
                                    FROM decisions d LEFT JOIN accounts a ON a.id=d.actor ORDER BY d.id DESC""")
            items = []
            for row in accounts:
                item = {key: row[key] for key in ("id", "username", "email", "status", "requested_at",
                                                  "reason", "role", "locked")}
                items.append(dict(item, version=self.review_version(row)))
            return {"accounts": items, "history": [dict(row) for row in history]}

    def decide(self, session, data, current_session):
        with self.as_admin(session, write=True) as db, current_session:
            action = data.get("action")
            fields = {"id", "version", "action", "note"}
            if action == "reject":
                fields.add("explanation")
            if action == "role":
                fields.add("role")
            transitions = {"approve": ("pending", "approved"), "reject": ("pending", "rejected"),
                           "reopen": ("rejected", "pending"), "role": ("approved", "approved"),
                           "suspend": ("approved", "suspended"), "reinstate": ("suspended", "approved")}
            if (set(data) != fields or not isinstance(action, str) or action not in transitions
                    or type(data["id"]) is not int or not 0 <= data["id"] < 2**63
                    or not isinstance(data["version"], str)):
                raise RequestError(400, "Invalid account decision.")
            row = db.execute("SELECT * FROM accounts WHERE id=?", (data["id"],)).fetchone()
            expected, status = transitions[action]
            if row is None or row["status"] != expected or row["locked"] or self.review_version(row) != data["version"]:
                raise RequestError(409, "This request has changed. Refresh the accounts list.")
            explanation = None
            if action == "reject":
                explanation = data["explanation"]
                if not isinstance(explanation, str) or not 1 <= len(explanation.strip()) <= 500:
                    raise RequestError(400, "Give the applicant an explanation of up to 500 characters.")
                explanation = explanation.strip()
            role = "user" if action == "approve" else row["role"]
            if action == "role":
                role = data["role"]
                if role not in PLUGIN_ROLES or role == row["role"]:
                    raise RequestError(400, "Choose a different role.")
            if action in ("role", "suspend") and row["role"] == "admin" and not self.has_admin(db, row["id"]):
                raise RequestError(409, "The last usable admin must keep access.")
            self.record(db, session.account_id, row["id"], action, data["note"], status, role, explanation)

    @staticmethod
    def has_admin(db, exclude=0):
        return db.execute("""SELECT 1 FROM accounts
                             WHERE status='approved' AND role='admin' AND locked=0 AND id!=?""", (exclude,)).fetchone()

    def operate(self, action, issuer, subject, note, verified_offline):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            account = db.execute("SELECT * FROM accounts WHERE issuer=? AND subject=?",
                                 (issuer, subject)).fetchone()
            if account is None:
                raise RequestError(404, "Sign in with the verified identity first.")
            target = account["id"]
            appointed = db.execute("SELECT 1 FROM decisions WHERE action='bootstrap'").fetchone()
            if action == "bootstrap":
                if account["locked"] or appointed or self.has_admin(db):
                    raise RequestError(409, "Cannot appoint the first admin.")
                return self.record(db, None, target, action, note, "approved", "admin")
            if not verified_offline:
                raise RequestError(400, "Check the identity offline first and confirm with --verified-offline.")
            if action == "recover":
                if not appointed or self.has_admin(db):
                    raise RequestError(409, "Recovery requires an existing lab with no usable admin.")
                db.execute("UPDATE accounts SET locked=0 WHERE id=?", (target,))
                return self.record(db, None, target, action, note, "approved", "admin")
            lock = action == "lock-authenticator"
            if action not in ("lock-authenticator", "restore-authenticator") or account["locked"] == lock:
                raise RequestError(409, "The authenticator is already in that state.")
            db.execute("UPDATE accounts SET locked=? WHERE id=?", (lock, target))
            self.record(db, None, target, action, note, account["status"], account["role"], account["explanation"])

    @staticmethod
    def record(db, actor, target, action, note, status, role, explanation=None):
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 500:
            raise RequestError(400, "Give a reason of up to 500 characters.")
        now = time.time()
        if action in ("role", "suspend", "reinstate", "email-change", "lock-authenticator",
                      "restore-authenticator", "recover"):
            db.execute("UPDATE accounts SET revoked_at=? WHERE id=?", (now, target))
        db.execute("""UPDATE accounts SET status=?, role=?, version=version+1, access_changed=?, explanation=?
                      WHERE id=?""", (status, role, now, explanation, target))
        db.execute("""INSERT INTO decisions (actor,target,action,decided_at,note,status,role,explanation)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   (actor, target, action, now, note.strip(), status, role, explanation))

    def request_access(self, session, data, current_session):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.checked_account(db, session)
            with current_session:
                self.submit(db, session, data, time.time())

    @staticmethod
    def submit(db, session, data, now):
        account_id = session.account_id
        counted = db.execute("""UPDATE accounts SET
                                attempts=CASE WHEN window_start<=? THEN 1 ELSE attempts+1 END,
                                window_start=CASE WHEN window_start<=? THEN ? ELSE window_start END
                                WHERE id=? AND (window_start<=? OR attempts<10)""",
                             (now - 60, now - 60, now, account_id, now - 60))
        if counted.rowcount != 1:
            raise RequestError(429, "Too many requests. Try again in a minute.")
        # Invalid and duplicate submissions count towards the rate limit too.
        reason = data.get("reason")
        if set(data) != {"reason"} or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            db.commit()
            raise RequestError(400, "Give a short reason of up to 500 characters.")
        updated = db.execute("""UPDATE accounts SET status='pending', requested_at=?, reason=?, version=version+1
                                WHERE id=? AND status='applicant'""", (now, reason.strip(), account_id))
        if updated.rowcount != 1:
            db.commit()
            raise RequestError(409, "This account already has a request.")
