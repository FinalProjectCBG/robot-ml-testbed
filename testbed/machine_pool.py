"""Private worker registry. Only digests of high-entropy bearer secrets reach SQLite."""
import hashlib
import json
import re
import secrets
from contextlib import contextmanager

from .plugin_ui import RequestError


def _digest(secret):
    return hashlib.sha256(secret.encode()).digest()


def _count(value, minimum=1, maximum=2**31 - 1):
    return type(value) is int and minimum <= value <= maximum


def _capabilities(items):
    return (isinstance(items, list) and len(items) <= 128 and
            all(isinstance(x, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", x) for x in items))


def _valid_report(data):
    return (set(data) == {"cpu", "ram_mib", "gpu_mib", "adapters", "simulators",
                          "isolation", "offline", "busy", "clean"}
            and _count(data["cpu"], maximum=65536) and _count(data["ram_mib"])
            and isinstance(data["gpu_mib"], list) and len(data["gpu_mib"]) <= 128
            and all(_count(memory) for memory in data["gpu_mib"])
            and _capabilities(data["adapters"]) and _capabilities(data["simulators"])
            and all(type(data[key]) is bool for key in ("isolation", "offline", "clean"))
            and _count(data["busy"], 0, 65536) and not (data["clean"] and data["busy"]))


def _valid_limits(limits, report):
    if (not isinstance(limits, dict)
            or set(limits) != {"executors", "cpu", "ram_mib", "gpus", "cache_gib", "downloads"}):
        return False
    cpu, memory, gpus = limits["cpu"], limits["ram_mib"], limits["gpus"]
    return (_count(limits["executors"], maximum=65536) and _count(limits["cache_gib"])
            and _count(limits["downloads"], maximum=65536)
            and (cpu is None or report and _count(cpu, 1, report["cpu"]))
            and (memory is None or report and _count(memory, 1, report["ram_mib"]))
            and (gpus is None or report and _count(gpus, 0, len(report["gpu_mib"]))))


class MachinePool:
    def __init__(self, accounts, clock):
        self.accounts = accounts
        self.clock = clock
        self.boot = secrets.token_hex(16)
        with accounts.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS enrollment (
                digest BLOB PRIMARY KEY, name TEXT NOT NULL, boot TEXT NOT NULL,
                expires REAL NOT NULL, issuer INTEGER NOT NULL, version INTEGER NOT NULL
            )""")

            db.execute("""CREATE TABLE IF NOT EXISTS workers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, digest BLOB UNIQUE,
                mode TEXT NOT NULL, limits TEXT NOT NULL, report TEXT, boot TEXT, last_seen REAL,
                quarantine INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
                drained INTEGER NOT NULL DEFAULT 0
            )""")

    @contextmanager
    def transaction(self):
        with self.accounts.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enroll(self, data):
        if (set(data) != {"code", "platform"} or data["platform"] != "linux"
                or not isinstance(data["code"], str)):
            raise RequestError(400, "Enrollment requires a code and a Linux worker.")
        with self.transaction() as db:
            digest = _digest(data["code"])
            ticket = db.execute("""SELECT e.name FROM enrollment e JOIN accounts a ON a.id=e.issuer
                                   WHERE e.digest=? AND e.boot=? AND e.expires>? AND a.version=e.version
                                   AND a.role='admin' AND a.status='approved' AND a.locked=0""",
                                (digest, self.boot, self.clock())).fetchone()
            if not ticket:
                raise RequestError(401, "Invalid or expired enrollment code.")
            if db.execute("SELECT 1 FROM workers WHERE name=?", (ticket["name"],)).fetchone():
                raise RequestError(409, "Machine already enrolled. Drain and remove it first.")
            worker_id = secrets.token_hex(16)
            token = secrets.token_urlsafe(32)
            limits = {"executors": 3, "cpu": None, "ram_mib": None, "gpus": None, "cache_gib": 50, "downloads": 1}
            db.execute("INSERT INTO workers (id,name,digest,mode,limits) VALUES (?,?,?,'active',?)",
                       (worker_id, ticket["name"], _digest(token), json.dumps(limits)))
            db.execute("DELETE FROM enrollment WHERE digest=?", (digest,))
            return {"id": worker_id, "token": token}

    def _worker(self, row):
        report = json.loads(row["report"]) if row["report"] else None
        limits = json.loads(row["limits"])
        passed = bool(report and report["isolation"] and report["offline"])
        health = "healthy" if passed else "failed" if report else "pending"
        age = self.clock() - row["last_seen"] if report and row["boot"] == self.boot else None
        if row["mode"] == "revoked":
            health = "revoked"
        elif report and (age is None or not 0 <= age < 60):
            health = "offline"
        cleanup = health == "offline" or bool(row["quarantine"])
        eligible = passed and row["mode"] in ("active", "paused")
        ready = passed and row["mode"] == "active" and not cleanup and report["busy"] < limits["executors"]
        return {"id": row["id"], "name": row["name"], "mode": row["mode"], "ready": ready,
                "eligible": eligible, "health": health, "limits": limits, "report": report,
                "cleanup_required": cleanup, "age": age, "generation": row["generation"],
                "removable": not cleanup and (row["mode"] == "revoked" or bool(row["drained"]))}

    def inventory(self, db):
        return [self._worker(row) for row in db.execute("SELECT * FROM workers ORDER BY rowid")]

    def authenticate(self, db, authorization):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", authorization)
        if match:
            row = db.execute("SELECT * FROM workers WHERE digest=?", (_digest(match[1]),)).fetchone()
            if row:
                return self._worker(row)
        raise RequestError(401, "Worker authentication required.")

    @staticmethod
    def quarantine(db, worker):
        db.execute("UPDATE workers SET quarantine=1, generation=generation+1 WHERE id=?", (worker["id"],))

    def check_in(self, authorization, report, *, observe):
        with self.transaction() as db:
            worker = self.authenticate(db, authorization)
            report = report.copy()
            restart = report.pop("restart", False)
            # A regular idle heartbeat can carry the previous checks. A worker
            # from a prior backend boot must explicitly confirm a fresh check.
            fresh = report.pop("fresh", restart or worker["age"] is not None)
            if type(restart) is not bool or type(fresh) is not bool or not _valid_report(report):
                raise RequestError(400, "Invalid worker check-in.")
            # Remember a missed heartbeat even after contact resumes. A zero busy
            # count alone does not prove that the old processes have been stopped.
            failed = worker["health"] == "healthy" and not (report["isolation"] and report["offline"])
            # A replacement process can arrive well before the heartbeat timeout.
            lost = restart or failed or worker["health"] == "offline"
            confirmed = report["clean"] and fresh and report["isolation"] and report["offline"]
            quarantine = (worker["cleanup_required"] or lost) and not confirmed
            db.execute("""UPDATE workers SET report=?, boot=?, last_seen=?, quarantine=?,
                          generation=generation+?, drained=? WHERE id=?""",
                       (json.dumps(report), self.boot, self.clock(), quarantine, lost,
                        worker["mode"] == "draining" and report["clean"] and not quarantine, worker["id"]))
            updated = self.authenticate(db, authorization)
            observe(updated)
            return {"ready": updated["ready"], "cleanup_required": updated["cleanup_required"],
                    "interval": 10, "limits": updated["limits"]}

    def manage(self, session, current_session, data):
        with self.accounts.as_admin(session, write=True) as db, current_session:
            if data.get("action") == "issue" and set(data) == {"action", "name"}:
                name = data["name"]
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}", name):
                    raise RequestError(400, "Enter a short machine name without paths or special characters.")
                code = secrets.token_urlsafe(32)
                now = self.clock()
                if db.execute("SELECT 1 FROM workers WHERE name=?", (name.strip(),)).fetchone():
                    raise RequestError(409, "Machine already enrolled. Drain and remove it first.")
                db.execute("DELETE FROM enrollment WHERE (boot=? AND expires<=?) OR name=? COLLATE NOCASE",
                           (self.boot, now, name.strip()))
                db.execute("INSERT INTO enrollment VALUES (?,?,?,?,?,?)",
                           (_digest(code), name.strip(), self.boot, now + 600, session.account_id, session.version))
                return 201, {"code": code, "expires_in": 600}
            action = data.get("action")
            fields = {"action", "id", "limits"} if action == "limits" else {"action", "id"}
            if set(data) != fields or not isinstance(data["id"], str):
                raise RequestError(400, "Invalid machine pool action.")
            row = db.execute("SELECT * FROM workers WHERE id=?", (data["id"],)).fetchone()
            if not row:
                raise RequestError(404, "Machine no longer registered.")
            worker = self._worker(row)
            target = worker["id"]
            if worker["mode"] == "revoked" and action not in ("remove", "clean"):
                raise RequestError(409, "Revocation is permanent. Enroll a new worker after cleanup.")
            if action == "revoke":
                db.execute("""UPDATE workers SET mode='revoked', digest=NULL, quarantine=1,
                              generation=generation+1 WHERE id=?""", (target,))
            elif action == "clean":
                if worker["mode"] != "revoked":
                    raise RequestError(409, "Only a revoked worker needs manual confirmation.")
                db.execute("UPDATE workers SET quarantine=0 WHERE id=?", (target,))
            elif action == "limits":
                if not _valid_limits(data["limits"], worker["report"]):
                    raise RequestError(400, "Choose valid limits within reported hardware capacity.")
                db.execute("UPDATE workers SET limits=? WHERE id=?", (json.dumps(data["limits"]), target))
            elif action in ("pause", "resume", "drain"):
                mode = {"pause": "paused", "resume": "active", "drain": "draining"}[action]
                db.execute("UPDATE workers SET mode=?, drained=? WHERE id=?",
                           (mode, mode == "draining" and worker["report"] is None, target))
            elif action == "remove":
                if not worker["removable"]:
                    raise RequestError(409, "Drain the worker and wait for confirmed cleanup first.")
                db.execute("DELETE FROM workers WHERE id=?", (target,))
            else:
                raise RequestError(400, "Invalid machine pool action.")
            return 200, {}
