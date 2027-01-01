"""Session-owned approved jobs for the shared worker pool."""
import re
import secrets
import threading
from copy import deepcopy
from dataclasses import dataclass, field, replace

from .plugin_ui import RequestError


@dataclass(frozen=True)
class Needs:
    """Combined model, reference and simulator requirements from trusted profiles."""
    cpu: int
    ram_mib: int
    adapters: tuple = ()
    simulator: str = None
    gpu_mib: int = 0
    cache_bytes: int = 0
    revisions: tuple = ()
    cache_files: tuple = ()


@dataclass(frozen=True)
class JobSpec:
    need: Needs
    payload: dict
    kind: str = "run"
    timeout: int = 3600
    validate: object = None
    evidence: object = None


@dataclass
class _Job:
    session: object
    campaign: str
    spec: JobSpec
    position: int = None
    status: str = "queued"
    assignment: str = None
    worker: str = None
    generation: int = None
    previous: str = None
    compatible: set = field(default_factory=set)
    shortages: dict = field(default_factory=dict)
    executor: int = None
    gpu: int = None
    completed: int = 0
    total: int = 0
    reuse: str = None
    result: dict = None
    deadline: float = None
    after_stop: str = "cancelled"


def _capacity(worker, field):
    return min(worker["report"][field], worker["limits"][field] or worker["report"][field])


def _eligible(worker, need, *, prior_matches=()):
    # A failed recheck clears the software inventory. Only previously matched
    # jobs can wait for it to return, subject to current hardware and limits.
    recovering = (not worker["eligible"] and worker["id"] in prior_matches
                  and worker["cleanup_required"] and worker["mode"] in ("active", "paused"))
    if (not (worker["eligible"] or recovering) or not isinstance(need, Needs)
            or any(type(n) is not int or n <= 0 for n in (need.cpu, need.ram_mib))
            or any(type(n) is not int or n < 0 for n in (need.gpu_mib, need.cache_bytes))):
        return False
    report, limits = worker["report"], worker["limits"]
    return (need.cpu <= _capacity(worker, "cpu") and need.ram_mib <= _capacity(worker, "ram_mib")
            and need.cache_bytes <= limits["cache_gib"] * 2**30
            and (recovering or (all(adapter in report["adapters"] for adapter in need.adapters)
                                and (not need.simulator or need.simulator in report["simulators"])))
            and (not need.gpu_mib or any(size >= need.gpu_mib for size in report["gpu_mib"][:limits["gpus"]])))


_WAIT = {"offline": "Compatible capacity is offline.", "busy": "Compatible capacity is busy.",
         "ready": "Waiting for a worker.", "incompatible": "No eligible machine. Review again.",
         "cache": "Waiting for model cache space."}
TRIAL_UNAVAILABLE = "No isolated worker is available. Review the ZIP again when one is ready."


def public_wait(reason):
    return {_WAIT["busy"]: "The queue is busy. Your request will start automatically.",
            _WAIT["offline"]: "Testing is temporarily unavailable. Your place in the queue is saved.",
            _WAIT["cache"]: "Waiting to prepare the model.",
            _WAIT["incompatible"]: "This combination is unavailable. Review your setup.",
            _WAIT["ready"]: "Waiting to start.",
            TRIAL_UNAVAILABLE: "Plugin checks are unavailable. Review the ZIP again later."}.get(reason, reason)


_FIELDS = {"start": {"reuse"}, "progress": {"completed", "total"}, "poll": set(),
           "unavailable": {"cleaned"}, "defer": {"cleaned"}, "invalid": {"cleaned"}, "failure": {"cleaned"},
           "finish": {"cleaned", "result"}}


def _validate_event(data):
    action = data.get("action")
    if (not isinstance(action, str) or action not in _FIELDS
            or set(data) != {"assignment", "action"} | _FIELDS[action]
            or not isinstance(data["assignment"], str)
            or action == "start" and data["reuse"] not in ("fetched", "reused", "private")
            or "cleaned" in data and type(data["cleaned"]) is not bool
            or "result" in data and not isinstance(data["result"], dict)):
        raise RequestError(400, "Invalid assignment event.")


class PoolJobs:
    def __init__(self, server, idle_timeout):
        self.idle_timeout = idle_timeout
        self.server = server
        self.pool = server.pool
        self.jobs = []
        self.turns = {}
        self.sequence = 0
        self.cached = {}
        self.other_busy = {}

    def observe(self, worker):
        """Called inside the heartbeat transaction, before another grant is possible."""
        with self.server.session_lock:
            managed = sum(j.worker == worker["id"] and j.generation == worker["generation"]
                          and j.executor is not None for j in self.jobs)
            self.other_busy[worker["id"]] = max(0, worker["report"]["busy"] - managed)
            # A failed check can clear the inventory before the next queue poll.
            # Remember each verified change even while another worker prepares.
            if worker["health"] != "healthy":
                return
            for job in self.jobs:
                if job.status not in ("queued", "preparing", "stopping"):
                    continue
                if _eligible(worker, job.spec.need):
                    job.compatible.add(worker["id"])
                else:
                    job.compatible.discard(worker["id"])

    def _release(self, job, status, evidence=None):
        self._record(job, status, evidence)
        job.status = status
        job.worker = job.assignment = job.executor = job.gpu = None
        session = job.session
        if not session:
            return
        if not any(j.session is session and j.campaign == job.campaign and
                   (j.assignment or j.status == "queued") for j in self.jobs):
            session.cancellations.pop(job.campaign, None)
            self.server.history.release(session, job.campaign)
            session.idle_until = self.server.clock() + self.idle_timeout

    def _can_claim(self, worker, job, now):
        return (worker["id"] != job.previous and job.shortages.get(worker["id"], now) <= now
                and self._slot(worker, job.spec.need) is not None)

    def _stop(self, job, after):
        self._record(job, "stopping")
        job.status, job.after_stop = "stopping", after

    def _refresh(self, db):
        workers = self.pool.inventory(db)
        by_id = {w["id"]: w for w in workers}
        self.jobs = [j for j in self.jobs if j.session or j.assignment]
        visits = {id(j.session): j.session for j in self.jobs if j.session}
        for session in visits.values():
            try:
                self._access(db, session)
            except RequestError:
                self.revoke(session)
        for job in self.jobs:
            if not job.assignment:
                continue
            if job.status == "running" and self.server.clock() >= job.deadline:
                self._stop(job, "interrupted")
            worker = by_id.get(job.worker)
            if (worker and worker["health"] == "healthy" and not worker["cleanup_required"]
                    and worker["generation"] == job.generation):
                if job.status == "preparing" and (
                        not _eligible(worker, job.spec.need)
                        or worker["mode"] == "paused" and any(
                            self._can_claim(other, job, self.server.clock()) for other in workers)):
                    self._stop(job, "queued")
                continue
            if job.status == "preparing" and job.previous is None:
                job.previous = job.worker
                self._release(job, "queued")
            elif job.status == "stopping":
                if worker and worker["cleanup_required"]:
                    continue
                self._release(job, job.after_stop)
            else:
                self._release(job, "interrupted")
        for job in self.jobs:
            if job.status == "queued":
                eligible = {w["id"] for w in workers if _eligible(w, job.spec.need, prior_matches=job.compatible)}
                if not eligible:
                    self._release(job, "invalid")
                elif eligible == {job.previous}:
                    self._release(job, "interrupted")
        return workers

    def sweep(self):
        # Refresh abandoned jobs even when no tab or worker is polling.
        if any(j.assignment or j.status == "queued" for j in self.jobs):
            with self.server.accounts.connect() as db:
                db.execute("PRAGMA busy_timeout=0")
                db.execute("BEGIN")
                with self.server.session_lock:
                    self._refresh(db)

    def availability(self, need, *, db=None):
        if db is not None:
            # Publication already holds the pool transaction and session lock.
            return self._availability(self.pool.inventory(db), need)
        with self.pool.transaction() as db, self.server.session_lock:
            return self._availability(self._refresh(db), need)

    def _availability(self, workers, need, *, prior_matches=()):
        matches = [worker for worker in workers if _eligible(worker, need, prior_matches=prior_matches)]
        if not matches:
            return "incompatible"
        if any(self._slot(worker, need) for worker in matches):
            return "ready"
        # Temporarily lost capacity can still match a campaign, but it cannot
        # qualify as an online worker for a plugin trial.
        return "busy" if any(not worker["cleanup_required"] for worker in matches) else "offline"

    def _access(self, db, session):
        token = next((key for key, visit in self.server.sessions.items() if visit is session), None)
        if token is None or not session.role:
            raise RequestError(401, "Sign in again.")
        self.server.check_session(token, session)
        self.server.accounts.checked_account(db, session)

    def revoke(self, session):
        """Under session_lock, retain only anonymous reservations awaiting cleanup."""
        for job in self.jobs:
            if job.session is session and job.assignment:
                job.session = job.campaign = None
                job.status, job.after_stop = "stopping", "cancelled"
                job.spec = JobSpec(job.spec.need, {})
        self.jobs = [job for job in self.jobs if job.session is not session]

    def submit(self, session, campaign, specs, *, save_run=False):
        with self.pool.transaction() as db, self.server.session_lock:
            self._access(db, session)
            workers = self._refresh(db)
            if (not isinstance(campaign, str) or not campaign or campaign in session.cancellations
                    or any(j.session is session and j.campaign == campaign for j in self.jobs)):
                raise RequestError(409, "Use a fresh approval.")
            if any(spec.kind not in ("run", "trial") or not isinstance(spec.payload, dict)
                   or type(spec.timeout) not in (int, float) or not 0 < spec.timeout <= (5 if spec.kind == "trial" else 3600)
                   for spec in specs):
                raise RequestError(400, "Invalid job profile.")
            if session.role not in ("admin", "moderator") and any(spec.kind == "trial" for spec in specs):
                raise RequestError(403, "Only a reviewer can request a plugin trial.")
            if not specs:
                raise RequestError(409, _WAIT["incompatible"])
            for spec in specs:
                availability = self._availability(workers, spec.need)
                if spec.kind == "trial" and availability not in ("ready", "busy"):
                    raise RequestError(503, TRIAL_UNAVAILABLE)
                if availability == "incompatible":
                    raise RequestError(409, _WAIT["incompatible"])
            jobs = [_Job(session, campaign, replace(spec, payload=deepcopy(spec.payload)),
                         position=i if save_run else None,
                         compatible={w["id"] for w in workers if _eligible(w, spec.need)})
                    for i, spec in enumerate(specs)]
            # Pool transaction -> session lock -> history writer. Commit the
            # approval and its reservation before the first claim is possible.
            if save_run:
                with self.server.history.approval(session, campaign, len(jobs), pool=True):
                    pass
            session.cancellations[campaign] = threading.Event()
            self.jobs.extend(jobs)

    def _record(self, job, status=None, evidence=None):
        if job.position is not None and job.session:
            self.server.history.progress(job.campaign, job.position, status or job.status, job.completed,
                                         job.total, job.reuse, evidence)

    def status(self, session, campaign):
        with self.pool.transaction() as db, self.server.session_lock:
            self._access(db, session)
            workers = self._refresh(db)
            rows = []
            for job in self.jobs:
                if job.session is session and job.campaign == campaign:
                    reason = ""
                    if job.status == "queued":
                        candidates = [w for w in workers if w["id"] != job.previous]
                        reason = _WAIT[self._availability(candidates, job.spec.need, prior_matches=job.compatible)]
                        now = self.server.clock()
                        if (job.shortages and any(job.shortages.get(w["id"], now) > now for w in candidates)
                                and not any(self._can_claim(w, job, now) for w in candidates)):
                            reason = _WAIT["cache"]
                    if job.status == "invalid":
                        reason = "Approved inputs or requirements changed. Review again."
                    rows.append({"status": job.status, "reason": reason, "completed": job.completed,
                                 "total": job.total, "reuse": job.reuse})
            if not rows:
                raise RequestError(404, "Unknown campaign.")
            return rows

    def claim(self, authorization, data):
        with self.pool.transaction() as db, self.server.session_lock:
            worker = self.pool.authenticate(db, authorization)
            workers = self._refresh(db)
            now = self.server.clock()
            if (set(data) != {"cached"} or not isinstance(data["cached"], list)
                    or any(not isinstance(item, str)
                           or not re.fullmatch("(?:git-sha1:)?[a-f0-9]{40}|sha256:[a-f0-9]{64}", item)
                           for item in data["cached"])):
                raise RequestError(400, "Invalid cached revisions.")
            self.cached[worker["id"]] = (now, set(data["cached"]))
            waiting = [job for job in self.jobs if job.status == "queued" and self._can_claim(worker, job, now)]
            # Bound the backlog of cache misses separately from ready jobs. Multiple
            # preparations can wait on one transfer without occupying any executor.
            limits = worker["limits"]
            preparing = sum(job.worker == worker["id"] and job.status == "preparing"
                            and not self._hit(worker, job.spec.need, now) for job in self.jobs)
            if preparing >= limits["downloads"] + limits["executors"]:
                waiting = [job for job in waiting if self._hit(worker, job.spec.need, now)]
            if not waiting:
                return {}
            # min is stable: first eligible job wins ties across campaigns.
            job = min(waiting, key=lambda j: self.turns.get(j.session.account_id, 0))
            need = job.spec.need
            if not self._hit(worker, need, now):
                for other in workers:
                    if self._hit(other, need, now) and self._can_claim(other, job, now):
                        return {}
            self.sequence += 1
            self.turns[job.session.account_id] = self.sequence
            job.status = "preparing"
            job.assignment = secrets.token_hex(16)
            job.worker = worker["id"]
            job.generation = worker["generation"]
            job.deadline = job.session.expires
            self._record(job)
            return {"assignment": job.assignment, "kind": job.spec.kind, "payload": job.spec.payload,
                    "remaining": job.session.expires - now}

    def _hit(self, worker, need, now):
        updated, cached = self.cached.get(worker["id"], (0, ()))
        # Revision-only claims remain valid for older callers without pinned file identities.
        required = need.cache_files or need.revisions
        return not required or (now - updated <= 10 and all(item in cached for item in required))

    def _slot(self, worker, need):
        if not worker["ready"] or not _eligible(worker, need):
            return None
        active = [j for j in self.jobs if j.worker == worker["id"] and j.executor is not None]
        limit = worker["limits"]["executors"] - self.other_busy.get(worker["id"], 0)
        if (len(active) >= limit or need.cpu + sum(j.spec.need.cpu for j in active) > _capacity(worker, "cpu")
                or need.ram_mib + sum(j.spec.need.ram_mib for j in active) > _capacity(worker, "ram_mib")):
            return None
        gpu = None
        if need.gpu_mib:
            sizes = worker["report"]["gpu_mib"][:worker["limits"]["gpus"]]
            taken = {j.gpu for j in active}
            gpu = next((i for i, size in enumerate(sizes) if i not in taken and size >= need.gpu_mib), None)
            if gpu is None:
                return None
        used = {job.executor for job in active}
        executor = next(n for n in range(limit) if n not in used)
        return {"executor": executor, "cpu": need.cpu, "ram_mib": need.ram_mib, "gpu": gpu}

    def result(self, session, campaign, index):
        with self.pool.transaction() as db, self.server.session_lock:
            self._access(db, session)
            jobs = [j for j in self.jobs if j.session is session and j.campaign == campaign]
            if type(index) is not int or not 0 <= index < len(jobs):
                raise RequestError(404, "Unknown job.")
            return jobs[index].result

    def cancel(self, session, campaign, index=None):
        with self.pool.transaction() as db, self.server.session_lock:
            self._access(db, session)
            jobs = [j for j in self.jobs if j.session is session and j.campaign == campaign]
            if not jobs or index is not None and (type(index) is not int or not 0 <= index < len(jobs)):
                raise RequestError(404, "Unknown job.")
            for job in jobs if index is None else [jobs[index]]:
                if job.assignment:
                    self._stop(job, "cancelled")
                elif job.status == "queued":
                    self._release(job, "cancelled")

    def _assignment(self, db, authorization, data):
        worker = self.pool.authenticate(db, authorization)
        self._refresh(db)
        for job in self.jobs:
            if job.worker == worker["id"] and job.assignment and job.assignment == data.get("assignment"):
                return worker, job
        raise RequestError(409, "Assignment expired.")

    def event(self, authorization, data):
        _validate_event(data)
        if data["action"] == "finish" and data["cleaned"]:
            with self.pool.transaction() as db, self.server.session_lock:
                _, job = self._assignment(db, authorization, data)
                prepare = job.spec.evidence if job.status == "running" else None
            # Validate the potentially large result outside both locks. Check
            # the assignment and access again below before committing it.
            evidence = prepare(data["result"]) if prepare else None
        if data["action"] == "start":
            with self.pool.transaction() as db, self.server.session_lock:
                worker, job = self._assignment(db, authorization, data)
                if job.status == "preparing" and not self._slot(worker, job.spec.need):
                    return {"wait": True}
                validate = job.spec.validate if job.status == "preparing" else None
            # Never hold session or store locks across an approval check.
            try:
                valid = validate is None or validate() is True
            except Exception:
                valid = False
        with self.pool.transaction() as db, self.server.session_lock:
            worker, job = self._assignment(db, authorization, data)
            action = data.get("action")
            if action == "poll":
                return {"stop": job.status == "stopping", "remaining": max(0, job.deadline - self.server.clock())}
            if action == "start" and job.status == "stopping":
                return {"stop": True}
            if action == "failure" and data.get("cleaned") is False:
                self.pool.quarantine(db, worker)
                self._refresh(db)
                return {}
            if action == "failure" and data.get("cleaned") is True:
                self._release(job, job.after_stop if job.status == "stopping" else "interrupted")
                return {}
            if action in ("unavailable", "defer") and job.status == "preparing" and data["cleaned"]:
                if action == "unavailable":
                    job.shortages[worker["id"]] = self.server.clock() + 10
                self._release(job, "queued")
                return {}
            if action == "invalid" and job.status == "preparing" and data.get("cleaned") is True:
                self._release(job, "invalid")
                return {}
            if action == "start" and job.status == "preparing":
                if not valid:
                    self._stop(job, "invalid")
                    return {"stop": True}
                slot = self._slot(worker, job.spec.need)
                if not slot:
                    return {"wait": True}
                job.status = "running"
                job.executor = slot["executor"]
                job.gpu = slot["gpu"]
                job.reuse = data["reuse"]
                now = self.server.clock()
                job.deadline = min(job.deadline, now + job.spec.timeout)
                self._record(job)
                return dict(slot, remaining=job.deadline - now)
            if action == "progress" and job.status == "running":
                done, total = data["completed"], data["total"]
                if (type(done) is not int or type(total) is not int or not 0 < total <= 2**31
                        or not job.completed <= done <= total or job.total and job.total != total):
                    raise RequestError(400, "Invalid job progress.")
                job.completed, job.total = done, total
                self._record(job)
                return {"stop": False, "remaining": job.deadline - self.server.clock()}
            if action == "finish" and job.status == "running" and data.get("cleaned") is True:
                if job.spec.evidence:
                    if evidence is None:
                        self._release(job, "interrupted")
                    else:
                        job.completed = job.total = evidence[2]
                        self._release(job, "complete", evidence)
                    return {}
                if job.spec.kind == "trial" and (set(data["result"]) != {"passed"}
                                                 or data["result"]["passed"] is not True):
                    self._release(job, "interrupted")
                    return {}
                job.result = data["result"]
                self._release(job, "complete")
                return {}
            raise RequestError(409, "Assignment is not in the expected state.")
