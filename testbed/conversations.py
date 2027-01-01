"""Private, persistent Workspace history. The account audit lives in a separate store."""
import fcntl
import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import plugin_scenarios, run_history
from .plugin_ui import RequestError, Session


ACCOUNT_LIMIT_BYTES = 2 * 1024**3
INSTALLATION_LIMIT_BYTES = 20 * 1024**3
# One isolated worker can return up to 16 MiB plus the evidence envelope.
EVIDENCE_BYTES = 17 * 1024**2


# Keep one authenticated visit for worker control. Each Workspace tab has its
# own editable state and proposal, including across a reload of that tab.
TAB_FIELDS = ("conversation", "revision", "history", "draft", "delegate", "assumptions",
              "pending_link", "checkpoints", "pending", "chat_turn", "last_run")


def model_ids(draft):
    if "models" in draft:
        return draft["models"]
    return [draft["model"]] if "model" in draft else []


def activate_tab(session, tab):
    if tab == session.tab:
        return
    if tab and not re.fullmatch("[0-9a-f]{32}", tab):
        raise RequestError(400, "Invalid Workspace tab.")
    session.tabs[session.tab] = {key: getattr(session, key) for key in TAB_FIELDS}
    view = session.tabs.pop(tab, None)
    if view is None:
        fresh = Session(session.role, session.root, session.expires)
        fresh.revision = 0
        view = {key: getattr(fresh, key) for key in TAB_FIELDS}
    session.tab = tab
    for key, value in view.items():
        setattr(session, key, value)


class Conversations:
    def __init__(self, directory, offline_demo, account_limit_bytes, installation_limit_bytes):
        if any(type(limit) is not int or limit <= 0 for limit in (account_limit_bytes, installation_limit_bytes)):
            raise ValueError("Choose a positive history limit in bytes.")
        self.account_limit = account_limit_bytes
        self.installation_limit = installation_limit_bytes
        self.path = Path(directory) / ("demo-history.sqlite3" if offline_demo else "history.sqlite3")
        if self.path.is_symlink():
            raise OSError("Choose a private history store without symbolic links.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                title TEXT NOT NULL, updated INTEGER NOT NULL, draft TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1, renamed INTEGER NOT NULL DEFAULT 0,
                messages TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS recent ON conversations (issuer, subject, updated DESC)")
            db.execute("""CREATE TABLE IF NOT EXISTS history_inputs (
                id TEXT PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL,
                model TEXT NOT NULL, data BLOB, link TEXT
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS owner_inputs ON history_inputs (issuer, subject)")
            db.execute("""CREATE TABLE IF NOT EXISTS conversation_inputs (
                conversation TEXT REFERENCES conversations(id) ON DELETE CASCADE,
                input TEXT REFERENCES history_inputs(id), PRIMARY KEY (conversation, input)
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS input_uses ON conversation_inputs (input)")
            db.execute("""CREATE TABLE IF NOT EXISTS history_reservations (
                ticket TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id),
                bytes INTEGER NOT NULL
            )""")
            run_history.create_tables(db)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._reap(db)

    @contextmanager
    def connect(self):
        if self.path.parent.is_symlink() or self.path.is_symlink():
            raise sqlite3.OperationalError("Linked history store")
        with closing(sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def recent(self, session, term=""):
        with self.connect() as db:
            rows = db.execute("""SELECT id, title, revision FROM conversations
                                 WHERE issuer=? AND subject=? ORDER BY updated DESC""", session.identity)
            query = term.strip().casefold()
            progress = run_history.active(db, session.identity)
            return [dict(row, **progress.get(row["id"], {})) for row in rows if query in row["title"].casefold()]

    def _usage(self, db, session):
        self._reap(db)
        # Count retained payload bytes, including UTF-8 titles, once per record.
        # A shared file has one input row, independently of its conversation links.
        return db.execute("""
            WITH usage(issuer, subject, bytes) AS (
                SELECT issuer, subject, length(CAST(title AS BLOB)) + length(draft) + length(messages)
                FROM conversations
                UNION ALL
                SELECT issuer, subject, length(model) + coalesce(length(link), length(data))
                FROM history_inputs
                UNION ALL
                SELECT issuer, subject, bytes FROM history_reservations
                JOIN conversations ON conversations.id=conversation
                UNION ALL
                SELECT issuer, subject, length(snapshot) FROM history_runs
                JOIN conversations ON conversations.id=conversation
                UNION ALL
                SELECT issuer, subject, length(result)+length(logs) FROM history_jobs
                JOIN history_runs USING(ticket) JOIN conversations ON conversations.id=conversation
                WHERE result IS NOT NULL
            )
            SELECT coalesce(sum(CASE WHEN issuer=? AND subject=? THEN bytes ELSE 0 END), 0),
                   coalesce(sum(bytes), 0) FROM usage""", session.identity).fetchone()

    def storage(self, session):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            used, total = self._usage(db, session)
        status = {"used": used, "limit": self.account_limit, "warning": used * 5 >= self.account_limit * 4,
                  "installation_warning": total * 5 >= self.installation_limit * 4}
        if session.role == "admin":
            status["installation"] = {"used": total, "limit": self.installation_limit}
        return status

    def _check_space(self, db, session):
        used, total = self._usage(db, session)
        if used > self.account_limit:
            raise RequestError(507, "Your account has insufficient history storage. "
                               "Delete an unneeded conversation to free space.")
        if total > self.installation_limit:
            raise RequestError(507, "The installation has insufficient history storage. "
                               "Delete an unneeded conversation or contact the operator.")

    @staticmethod
    def _find(db, session, identity):
        row = db.execute("""SELECT id, title, revision, draft, messages FROM conversations
                            WHERE id=? AND issuer=? AND subject=?""", (identity, *session.identity)).fetchone()
        if not row:
            raise RequestError(404, "Conversation not found.")
        return row

    @staticmethod
    def _visible_messages(session, messages):
        # A former admin can reopen the chat after a role change. Apply the
        # current role to browser reads and provider context, never to storage.
        if session.role == "admin":
            return messages
        from .pool_campaign import public_reply
        return [dict(item, content=public_reply(item["content"])) if item["role"] == "assistant" else item
                for item in messages]

    def get(self, session, identity, *, opening=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._find(db, session, identity)
            self._reap(db)
            draft = json.loads(row["draft"])
            saved = dict(row, draft=draft, messages=self._visible_messages(session, json.loads(row["messages"])))
            saved["runs"] = run_history.list_runs(db, identity)
            if opening:
                saved["models"] = self._models(db, session, draft)
            return saved

    @staticmethod
    def _models(db, session, draft):
        models = []
        for key in model_ids(draft):
            item = db.execute("""SELECT model, link FROM history_inputs
                                 WHERE id=? AND issuer=? AND subject=?""", (key, *session.identity)).fetchone()
            if item:
                session.models[key] = json.loads(item["model"])
                models.append(session.models[key])
                if item["link"]:
                    session.model_links[key] = tuple(json.loads(item["link"]))
        return models

    def previous(self, session, selection):
        """An unchanged review through chat or Advanced setup is also a rerun."""
        if not session.revision:
            return
        with self.connect() as db:
            self._find(db, session, session.conversation)
            rows = db.execute("""SELECT ticket, json_extract(snapshot, '$.selection') AS selection
                                 FROM history_runs WHERE conversation=? AND approved_at IS NOT NULL
                                 ORDER BY approved_at DESC""", (session.conversation,))
            for row in rows:
                approved = json.loads(row["selection"])
                plugin_scenarios.normalize_scope(approved)
                if approved == selection:
                    return self.rerun(session, row["ticket"])

    def rerun(self, session, ticket):
        with self.connect() as db:
            self._find(db, session, session.conversation)
            row = db.execute("""SELECT snapshot FROM history_runs WHERE conversation=? AND ticket=?
                                AND approved_at IS NOT NULL""", (session.conversation, ticket)).fetchone()
            if not row:
                raise RequestError(404, "No such saved run.")
            saved = json.loads(row["snapshot"])
            self._models(db, session, saved["selection"])
            return saved

    def chat_context(self, session, ticket, limit):
        """A visit can hold models and approvals from several different conversations."""
        if not session.revision and not ticket:
            return set(), [], False
        with self.connect() as db:
            db.execute("BEGIN")
            self._find(db, session, session.conversation)
            models = {row["input"] for row in db.execute(
                "SELECT input FROM conversation_inputs WHERE conversation=?", (session.conversation,))}
            if not ticket:
                row = db.execute("""SELECT ticket FROM history_runs WHERE conversation=? AND approved_at IS NOT NULL
                                    ORDER BY approved_at DESC LIMIT 1""", (session.conversation,)).fetchone()
                if not row:
                    return models, [], False
                ticket = row["ticket"]
            rows = run_history.load(db, session.conversation, ticket, "", limit=limit)["results"]
            # The active job may be outside the provider's bounded result summary.
            active = db.execute("""SELECT 1 FROM history_jobs WHERE ticket=?
                                   AND status IN ('queued','preparing','running','stopping') LIMIT 1""",
                                (ticket,)).fetchone()
            return models, rows, active is not None

    def run(self, session, identity, ticket, url, suffix):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._find(db, session, identity)
            self._reap(db)
            state = run_history.load(db, identity, ticket, url)
            if not suffix:
                return state, None
            for number, child in enumerate(state["results"], 1):
                if suffix.startswith(f"/{number}/") and child.get("report"):
                    row = db.execute("SELECT logs FROM history_jobs WHERE ticket=? AND position=?",
                                     (ticket, number-1)).fetchone()
                    return child, json.loads(row["logs"])
            raise RequestError(404, "No such result.")

    def policy(self, session, key):
        with self.connect() as db:
            row = db.execute("""SELECT data FROM history_inputs WHERE id=? AND issuer=? AND subject=?""",
                             (key, *session.identity)).fetchone()
            if not row:
                raise RequestError(404, "Private upload unavailable.")
            return row["data"]

    def uploads(self, session):
        with self.connect() as db:
            return [json.loads(row["model"]) for row in db.execute("""
                SELECT model FROM history_inputs WHERE issuer=? AND subject=? AND data IS NOT NULL
                ORDER BY rowid DESC""", session.identity)]

    def reuse(self, session, data):
        key = data.get("id")
        if set(data) != {"id"} or not isinstance(key, str):
            raise RequestError(400, "Choose one saved upload.")
        with self.connect() as db:
            row = db.execute("""SELECT model FROM history_inputs
                                WHERE id=? AND issuer=? AND subject=? AND data IS NOT NULL""",
                             (key, *session.identity)).fetchone()
            if not row:
                raise RequestError(404, "Private upload unavailable.")
            model = json.loads(row["model"])
        session.pending = session.chat_turn = None
        session.draft["models"] = [key]
        self.save(session, model["name"])
        session.models[key] = model
        return model

    def forget_deleted(self, session):
        if not session.models:
            return
        with self.connect() as db:
            available = {row["id"] for row in db.execute(
                "SELECT id FROM history_inputs WHERE issuer=? AND subject=?", session.identity)}
        for key in session.models.keys() - available:
            del session.models[key]
            session.model_links.pop(key, None)
            (session.root / (key + ".npz")).unlink(missing_ok=True)

    @staticmethod
    def check_revision(row, revision):
        if type(revision) is not int or revision != row["revision"]:
            raise RequestError(409, "This conversation changed. Refresh and try again.")

    def check_edit(self, session, headers):
        if (headers.get("X-Conversation", session.conversation) != session.conversation
                or headers.get("X-Revision", str(session.revision)) != str(session.revision)):
            raise RequestError(409, "This conversation changed. Refresh and try again.")
        if session.revision:
            with self.connect() as db:
                self.check_revision(self._find(db, session, session.conversation), session.revision)

    def rename(self, session, identity, data):
        title = data.get("title")
        if (set(data) != {"revision", "title"} or not isinstance(title, str)
                or not title.isprintable() or not 1 <= len(title.strip()) <= 100):
            raise RequestError(400, "Enter a title of up to 100 characters.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._find(db, session, identity)
            self.check_revision(row, data["revision"])
            db.execute("""UPDATE conversations SET title=?, renamed=1, revision=revision+1, updated=?
                          WHERE id=?""", (title.strip(), time.time_ns(), identity))
            self._check_space(db, session)
        if session.conversation == identity and session.revision == row["revision"]:
            session.revision += 1
        return {"id": identity, "title": title.strip(), "revision": row["revision"] + 1}

    def _lease_path(self, ticket):
        if not re.fullmatch("[0-9a-f]{32}", ticket):
            raise sqlite3.OperationalError("Invalid run lease")
        return self.path.with_name(f".{self.path.stem}-{ticket}.lock")

    def _reap(self, db):
        # Completion and sign-out release their locks without waiting on a
        # history writer under the pool/session locks. The next writer also
        # reclaims abandoned reservations after a listener crash.
        for row in db.execute("SELECT ticket FROM history_reservations").fetchall():
            path = self._lease_path(row["ticket"])
            try:
                handle = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
            except FileNotFoundError:
                pass
            else:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    path.unlink()
                except BlockingIOError:
                    continue
                finally:
                    os.close(handle)
            run_history.interrupt(db, row["ticket"])
            db.execute("DELETE FROM history_reservations WHERE ticket=?", (row["ticket"],))

    def progress(self, ticket, index, status, completed, total, reuse, evidence):
        result, logs = evidence[:2] if evidence else (None, None)
        with self.connect() as db:
            changed = db.execute("""UPDATE history_jobs SET status=?, completed=?, total=?, reuse=?, result=?, logs=?
                                    WHERE ticket=? AND position=? AND status IN ('queued','preparing','running','stopping')""",
                                 (status, completed, total, reuse, result, logs, ticket, index))
            if not changed.rowcount:
                raise RequestError(409, "Job no longer active.")
            if status not in ("queued", "preparing", "running", "stopping"):
                db.execute("UPDATE history_reservations SET bytes=bytes-? WHERE ticket=?", (EVIDENCE_BYTES, ticket))
            db.execute("""UPDATE conversations SET updated=? WHERE id=(
                              SELECT conversation FROM history_runs WHERE ticket=?)""", (time.time_ns(), ticket))

    @contextmanager
    def approval(self, session, ticket, combinations, *, pool=False):
        """Serialize the final revision check and dispatch with edits and deletion."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.check_revision(self._find(db, session, session.conversation), session.revision)
            path = self._lease_path(ticket)
            handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(handle, fcntl.LOCK_SH)
                session.run_leases[ticket] = handle
                db.execute("INSERT INTO history_reservations VALUES (?, ?, ?)",
                           (ticket, session.conversation, combinations * EVIDENCE_BYTES))
                if pool:
                    run_history.approve(db, session.conversation, ticket, combinations)
                self._check_space(db, session)
                yield
                session.run_conversations[ticket] = session.conversation
            except BaseException:
                self.release(session, ticket)
                path.unlink(missing_ok=True)
                raise
        if pool:
            session.revision += 1

    @staticmethod
    def release(session, ticket):
        handle = session.run_leases.pop(ticket, None)
        if handle is not None:
            os.close(handle)

    def delete(self, session, identity, data):
        if set(data) != {"revision", "confirm"} or data["confirm"] is not True:
            raise RequestError(400, "Confirm deletion of this conversation.")
        with self.connect() as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            row = self._find(db, session, identity)
            self.check_revision(row, data["revision"])
            self._reap(db)
            if db.execute("SELECT 1 FROM history_reservations WHERE conversation=?", (identity,)).fetchone():
                raise RequestError(409, "Finish or cancel the active run before deleting this conversation.")
            db.execute("DELETE FROM conversations WHERE id=?", (identity,))
            db.execute("""DELETE FROM history_inputs WHERE issuer=? AND subject=? AND NOT EXISTS
                          (SELECT 1 FROM conversation_inputs WHERE input=history_inputs.id)""", session.identity)

    def save(self, session, title, *, message=None, reply=None, upload=False, policy=None, proposal=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            messages = []
            if session.revision:
                row = self._find(db, session, session.conversation)
                self.check_revision(row, session.revision)
                messages = json.loads(row["messages"])
            if policy:
                model, data = policy
                db.execute("INSERT INTO history_inputs VALUES (?, ?, ?, ?, ?, NULL)",
                           (model["id"], *session.identity, json.dumps(model), data))
            for key in model_ids(session.draft):
                if key in session.model_links:
                    db.execute("INSERT OR IGNORE INTO history_inputs VALUES (?, ?, ?, ?, NULL, ?)",
                               (key, *session.identity, json.dumps(session.models[key]), json.dumps(session.model_links[key])))
            # The first request fixes the suggested title. An upload event
            # alone leaves room for a more useful model and task label.
            requested = bool(message) and not upload
            if requested:
                title = " ".join(message.split())[:100]
            if message:
                messages.append({"role": "user", "content": message})
            if reply:
                messages.append({"role": "assistant", "content": reply})
            db.execute("""INSERT INTO conversations (id, issuer, subject, title, updated, draft, messages, renamed)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,
                          title=CASE WHEN renamed THEN title ELSE excluded.title END, renamed=renamed OR excluded.renamed,
                          revision=revision+1, draft=excluded.draft, messages=excluded.messages
                          WHERE issuer=excluded.issuer AND subject=excluded.subject""",
                       (session.conversation, *session.identity, title, time.time_ns(), json.dumps(session.draft),
                        json.dumps(messages), requested))
            for key in model_ids(session.draft):
                if not db.execute("SELECT 1 FROM history_inputs WHERE id=? AND issuer=? AND subject=?",
                                  (key, *session.identity)).fetchone():
                    raise RequestError(404, "Saved model unavailable.")
                db.execute("INSERT OR IGNORE INTO conversation_inputs VALUES (?, ?)", (session.conversation, key))
            run_history.review(db, session, proposal)
            self._check_space(db, session)
        session.revision += 1
        if reply:
            session.history = self._visible_messages(session, messages[-12:])
