"""Reviewed work and its ordered combinations, independent of a browser visit."""
import json
import time

from . import plugin_reports
from .plugin_ui import RequestError


def create_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS history_runs (
        ticket TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        snapshot TEXT NOT NULL, approved_at REAL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS run_order ON history_runs (conversation, approved_at DESC)")
    db.execute("""CREATE TABLE IF NOT EXISTS history_jobs (
        ticket TEXT NOT NULL REFERENCES history_runs(ticket) ON DELETE CASCADE,
        position INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
        completed INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0, reuse TEXT, result BLOB, logs BLOB,
        PRIMARY KEY (ticket, position)
    )""")


def review(db, session, proposal):
    if not proposal and session.pending and session.pending[2] == session.draft:
        # Answering a question about an unchanged proposal preserves it.
        return
    # Charge for the reviewed work once. A later draft can replace an unapproved
    # preview, but cannot overwrite an approval or reactivate its ticket.
    db.execute("DELETE FROM history_runs WHERE conversation=? AND approved_at IS NULL", (session.conversation,))
    if proposal and proposal.get("pool"):
        ticket, _, selection, _, jobs = session.pending
        snapshot = dict(selection=selection, proposal=proposal, approved_by=session.username,
                        requests=[job["request"] for job in jobs])
        db.execute("INSERT INTO history_runs (ticket, conversation, snapshot) VALUES (?, ?, ?)",
                   (ticket, session.conversation, json.dumps(snapshot)))


def approve(db, conversation, ticket, count):
    now = time.time()
    changed = db.execute("""UPDATE history_runs SET approved_at=?
                            WHERE ticket=? AND conversation=? AND approved_at IS NULL""",
                         (now, ticket, conversation))
    if not changed.rowcount:
        raise RequestError(409, "Review a fresh proposal.")
    db.executemany("INSERT INTO history_jobs (ticket, position) VALUES (?, ?)",
                   ((ticket, index) for index in range(count)))
    db.execute("UPDATE conversations SET updated=?, revision=revision+1 WHERE id=?", (time.time_ns(), conversation))


def status(states):
    for active in ("running", "stopping", "preparing", "queued"):
        if active in states:
            return active
    if len(states) == 1:
        return next(iter(states))
    return "partial" if "complete" in states else "failed"


def active(db, identity):
    """Count all jobs of an active run without loading reports in the sidebar."""
    rows = db.execute("""
        SELECT conversation, status, completed, total FROM history_reservations
        JOIN history_jobs USING(ticket) JOIN conversations ON conversation=conversations.id
        WHERE issuer=? AND subject=? AND EXISTS (
            SELECT 1 FROM history_jobs AS active
            WHERE active.ticket=history_reservations.ticket AND active.status IN ('queued','preparing','running','stopping')
        )
    """, identity)
    groups = {}
    for row in rows:
        groups.setdefault(row["conversation"], []).append(row)
    progress = {}
    for key, jobs in groups.items():
        progress[key] = {"status": status({job["status"] for job in jobs})}
        if all(job["total"] for job in jobs):
            progress[key].update(completed=sum(job["completed"] for job in jobs),
                                 total=sum(job["total"] for job in jobs))
    return progress


def list_runs(db, conversation):
    rows = db.execute("""SELECT ticket AS id, approved_at, json_extract(snapshot, '$.approved_by') AS approved_by
                         FROM history_runs WHERE conversation=? AND approved_at IS NOT NULL
                         ORDER BY approved_at DESC""", (conversation,))
    runs = []
    for row in rows:
        jobs = db.execute("SELECT status FROM history_jobs WHERE ticket=?", (row["id"],))
        runs.append(dict(row, status=status({job["status"] for job in jobs}),
                         url=f"/api/conversations/{conversation}/runs/{row['id']}"))
    return runs


def interrupt(db, ticket):
    db.execute("""UPDATE history_jobs SET status='interrupted' WHERE ticket=?
                  AND status IN ('queued','preparing','running','stopping')""", (ticket,))


def load(db, conversation, ticket, url, *, limit=-1):
    row = db.execute("""SELECT snapshot, approved_at FROM history_runs
                        WHERE conversation=? AND ticket=? AND approved_at IS NOT NULL""",
                     (conversation, ticket)).fetchone()
    if not row:
        raise RequestError(404, "No such saved run.")
    saved = json.loads(row["snapshot"])
    proposal = saved["proposal"]
    pairs = (pair for pair in proposal["pairs"] if not pair.get("reason"))
    results = []
    jobs = db.execute("""SELECT status, position AS 'index', completed, total, reuse, result FROM history_jobs
                         WHERE ticket=? ORDER BY position LIMIT ?""", (ticket, limit))
    for job, pair in zip(jobs, pairs):
        result = dict(job, model=pair["model"], preset=pair["preset"],
                      task=pair.get("task"), scenarios=pair["scenarios"])
        evidence = result.pop("result")
        if evidence:
            result.update(json.loads(evidence))
            child_url = f"{url}/{job['index'] + 1}"
            for key in ("report_url", "replay_url"):
                if key in result:
                    result[key] = child_url + result[key]
            for entry in plugin_reports.entries(result["report"]):
                if "log_url" in entry:
                    entry["log_url"] = child_url + entry["log_url"]
        if result["status"] == "interrupted":
            result["reason"] = "Incomplete evidence. This job is unscored. Review a new proposal to try again."
        elif result["status"] == "cancelled":
            result["reason"] = "Cancelled. This job is unscored."
        elif result["status"] == "invalid":
            result["reason"] = "Approved inputs or requirements changed. This job is unscored. Review again."
        results.append(result)
    return dict(saved, id=ticket, approved_at=row["approved_at"], status=status({r["status"] for r in results}), pool=True,
                simulator=proposal["environment"], models=proposal["models"], pairs=proposal["pairs"], results=results)
