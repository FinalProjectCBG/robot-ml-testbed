"""Trusted worker host. Only the sandbox receives an execution request and verified files."""
import base64
import hashlib
import queue
import threading
import time
from contextlib import ExitStack, suppress

from .model_cache import CacheBusy, CacheError
from .plugin_models import MAX_MODEL_BYTES, policy_inputs
from .pool_isolation import IsolationError
from .worker_client import WorkerError


class Worker:
    def __init__(self, client, cache, box, *, cpu, ram_mib, gpu_mib, clock=time.monotonic):
        self.client = client
        self.clock = clock
        self.cache = cache
        self.box = box
        self.hardware = dict(cpu=cpu, ram_mib=ram_mib, gpu_mib=gpu_mib)
        self.ready = threading.Event()

        self.active = set()
        self.lock = threading.Lock()
        self.changed = threading.Event()
        self.fault = threading.Event()

    def heartbeat(self, passed, *, restart=False, fresh=False):
        with self.lock:
            busy = sum(job.running for job in self.active)
            passed = passed and not self.fault.is_set() and bool(self.box.adapters and self.box.simulators)
            clean = passed and not self.active
        report = dict(self.hardware, adapters=self.box.adapters, simulators=self.box.simulators,
                      isolation=passed, offline=passed, busy=busy, clean=clean, fresh=fresh)
        if restart:
            report["restart"] = True
        sent = self.clock()
        reply = self.client.check_in(report)
        self.rechecking = reply["cleanup_required"]
        self.checked = sent
        if self.rechecking:
            self.cancel_all()
            if passed:
                self.changed.set()
        limits = reply["limits"]
        self.cache.configure(budget=limits["cache_gib"] * 2**30, downloads=limits["downloads"])
        self.executors = limits["executors"]
        self.downloads = limits["downloads"]

    def cancel_all(self):
        with self.lock:
            for job in self.active:
                job.cancel.set()

    def check_in(self, stop):
        while not stop.is_set():
            self.changed.wait(10)
            self.changed.clear()
            if not stop.is_set():
                try:
                    passed = True
                    recheck = self.rechecking or self.clock() - self.checked >= 60
                    if recheck:
                        # Recovery may remove this instance's old containers. Wait
                        # for current assignments to acknowledge cancellation first.
                        with self.lock:
                            if self.active:
                                for job in self.active:
                                    job.cancel.set()
                                continue
                        passed = self.box.check()
                        if not passed:
                            self.fault.set()
                    self.heartbeat(passed, fresh=recheck)
                except (WorkerError, OSError, ValueError, TypeError, KeyError):
                    # A failed check-in or cache update must retire this process
                    # so the service can restart and repeat the startup checks.
                    self.fault.set()
                    stop.set()
                    self.cancel_all()

    def serve(self, stop):
        self.stop = stop
        passed = self.box.check()
        self.heartbeat(passed, restart=getattr(self.box, "instance", None) is not None, fresh=True)
        if not passed:
            return
        heartbeat = threading.Thread(target=self.check_in, args=(stop,))
        heartbeat.start()
        self.ready.set()
        try:
            while not stop.is_set():
                if self.fault.is_set():
                    break
                with self.lock:
                    # The scheduler bounds pending downloads plus one batch of waiters.
                    # Keep room for a full batch of ready work even if they all share one fetch.
                    preparing = sum(job.fetching for job in self.active)
                    pending = min(preparing, self.downloads + self.executors)
                    capacity = len(self.active) - pending < self.executors
                requested = self.clock()
                if capacity and not self.rechecking and requested - self.checked < 60:
                    claim = self.client.post("/api/worker/claim", {"cached": self.cache.cached_files()})
                    if claim and not stop.is_set():
                        job = Assignment(self, claim, requested)
                        with self.lock:
                            self.active.add(job)
                        job.start()
                        with self.lock:
                            if len(self.active) < self.executors:
                                continue
                stop.wait(0.2)
        except WorkerError:
            # A lost claim response could leave an unknown preparation on this identity.
            # Retire it and let the backend recover the assignment after contact loss.
            stop.set()
        finally:
            stop.set()
            self.changed.set()
            self.cancel_all()
            heartbeat.join()
            with self.lock:
                active = list(self.active)
            for job in active:
                job.join()
            if self.clock() - self.checked < 60:
                with suppress(WorkerError, OSError, ValueError, TypeError, KeyError):
                    self.heartbeat(True)


class Assignment(threading.Thread):
    def __init__(self, host, claim, requested):
        super().__init__()
        self.host = host
        self.claim = claim
        self.running = False
        self.fetching = False
        self.cancel = threading.Event()
        self.progress = queue.Queue()
        self.contacted = requested
        self.deadline = requested + claim["remaining"]
        self.done = threading.Event()

    def watchdog(self):
        # A blocked cache fill, progress report or poll must not extend authorization.
        while not self.done.is_set():
            remaining = min(self.deadline, self.contacted + 60, self.host.checked + 60) - self.host.clock()
            if remaining <= 0:
                self.cancel.set()
                return
            self.done.wait(min(remaining, 0.05))

    def event(self, action, **fields):
        sent = self.host.clock()
        body = dict(fields, action=action, assignment=self.claim["assignment"])
        try:
            reply = self.host.client.post("/api/worker/job", body)
        except WorkerError as error:
            if error.status == 401:
                self.host.cancel_all()
                self.host.stop.set()
            raise
        self.contacted = max(self.contacted, sent)
        if "remaining" in reply:
            self.deadline = min(self.deadline, sent + reply["remaining"])
        return reply

    def monitor(self):
        while not self.cancel.is_set():
            try:
                try:
                    done = self.progress.get(timeout=0.25)
                    if done is None:
                        return
                    reply = self.event("progress", completed=done[0], total=done[1])
                except queue.Empty:
                    reply = self.event("poll")
                if reply.get("stop"):
                    self.cancel.set()
            except WorkerError:
                self.cancel.set()

    def prepare(self, stack, payload):
        files, public = {}, []
        for role in ("model", "reference"):
            if role not in payload:
                continue
            model = payload[role]
            if "data" in model:
                data = base64.b64decode(model["data"], validate=True)
                if hashlib.sha256(data).hexdigest() != model["sha256"]:
                    raise CacheError("Invalid policy")
                files[role + "/policy.npz"] = data, model["sha256"]
            else:
                self.fetching = True
                try:
                    prepared = stack.enter_context(self.host.cache.prepare(model, role=role, cancel=self.cancel))
                    public.append(prepared)
                    files.update(prepared.files)
                finally:
                    self.fetching = False
        if policy := payload.get("policy"):
            digests = set()
            for source, _ in files.values():
                if isinstance(source, bytes):
                    data = source
                else:
                    with source.open("rb") as stream:
                        data = stream.read(MAX_MODEL_BYTES + 1)
                if len(data) > MAX_MODEL_BYTES or hashlib.sha256(data).digest() in digests:
                    raise CacheError("Invalid policy")
                digests.add(hashlib.sha256(data).digest())
                try:
                    joints, channels = policy_inputs(data)
                except ValueError:
                    raise CacheError("Invalid policy") from None
                if joints != policy["joints"] or not set(channels) <= set(policy["channels"]):
                    raise CacheError("Incompatible policy")
        return files, public

    def execute(self, stack):
        payload = self.claim["payload"]
        files, public = ({}, []) if self.claim["kind"] == "trial" else self.prepare(stack, payload)
        reuse = "private"
        if public:
            reuse = "fetched" if any(item.reuse == "fetched" for item in public) else "reused"
        while not self.cancel.is_set():
            for item in public:
                item.verify()
            grant = self.event("start", reuse=reuse)
            if grant.get("stop"):
                break
            if grant.get("wait"):
                # Another job took the last compatible resource during preparation.
                # Drop pins before returning this unstarted job to the queue.
                return None
            remaining = self.deadline - self.host.clock()
            if remaining <= 0 or self.cancel.is_set():
                break
            self.running = True
            self.host.changed.set()
            if self.claim["kind"] == "trial":
                passed = self.host.box.trial(payload, timeout=min(5, remaining), cancel=self.cancel)
                return {"passed": passed is True}
            return self.host.box.run(payload["request"], files, plugins=payload["plugins"],
                                     cpus=grant["cpu"], memory_mib=grant["ram_mib"], gpu=grant["gpu"],
                                     timeout=remaining, cancel=self.cancel,
                                     progress=lambda n, total: self.progress.put((n, total)))
        raise ValueError("Stopped")

    def run(self):
        watchdog = threading.Thread(target=self.watchdog)
        watchdog.start()
        try:
            self.perform()
        finally:
            self.done.set()
            watchdog.join()
            with self.host.lock:
                self.host.active.remove(self)
            self.host.changed.set()

    def perform(self):
        monitor = threading.Thread(target=self.monitor)
        monitor.start()
        cleaned = True
        action = "failure"
        try:
            try:
                with ExitStack() as stack:
                    answer = self.execute(stack)
            finally:
                self.progress.put(None)
                monitor.join()
            if not self.cancel.is_set():
                if answer is None:
                    action = "defer"
                else:
                    self.event("finish", result=answer, cleaned=True)
                    return
        except CacheBusy:
            if not self.cancel.is_set():
                action = "unavailable"
        except (CacheError, OSError):
            if not self.running and not self.cancel.is_set():
                action = "invalid"
        except IsolationError as error:
            cleaned = error.cleaned
            if not cleaned or not self.host.box.adapters or not self.host.box.simulators:
                self.host.fault.set()
                self.host.cancel_all()
        except (WorkerError, ValueError):
            pass
        if action != "failure":
            # Cancellation may have changed a preparing job to stopping while
            # we were releasing a cache pin. Confirm cleanup in that state too.
            try:
                self.event(action, cleaned=cleaned)
                return
            except WorkerError:
                pass
        try:
            self.event("failure", cleaned=cleaned)
        except WorkerError as error:
            if error.status != 409:
                self.host.stop.set()
