"""Trusted worker host. Only the sandbox receives an execution request and verified files."""
import base64
import hashlib
import queue
import threading
import time
from contextlib import ExitStack, suppress

from .pool_isolation import IsolationError
from .worker_client import WorkerError


class Worker:
    def __init__(self, client, cache, box, *, cpu, ram_mib, gpu_mib):
        self.client = client
        self.cache = cache
        self.box = box
        self.hardware = dict(cpu=cpu, ram_mib=ram_mib, gpu_mib=gpu_mib)
        self.ready = threading.Event()

        self.active = set()
        self.lock = threading.Lock()
        self.changed = threading.Event()
        self.fault = threading.Event()

    def heartbeat(self, passed):
        with self.lock:
            busy = sum(job.running for job in self.active)
            passed = passed and not self.fault.is_set() and bool(self.box.adapters and self.box.simulators)
            clean = passed and not self.active
        reply = self.client.check_in(dict(self.hardware, adapters=self.box.adapters, simulators=self.box.simulators,
                                          isolation=passed, offline=passed, busy=busy, clean=clean))
        if reply["cleanup_required"]:
            self.cancel_all()
        limits = reply["limits"]
        self.cache.configure(budget=limits["cache_gib"] * 2**30, downloads=limits["downloads"])
        self.executors = limits["executors"]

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
                    self.heartbeat(True)
                except WorkerError:
                    self.cancel_all()
                    stop.set()

    def serve(self, stop):
        self.stop = stop
        passed = self.box.check()
        self.heartbeat(passed)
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
                    capacity = len(self.active) < self.executors
                if capacity:
                    requested = time.monotonic()
                    claim = self.client.post("/api/worker/claim", {"cached": self.cache.revisions()})
                    if claim:
                        job = Assignment(self, claim, requested)
                        with self.lock:
                            self.active.add(job)
                        job.start()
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
            with suppress(WorkerError):
                self.heartbeat(True)


class Assignment(threading.Thread):
    def __init__(self, host, claim, requested):
        super().__init__()
        self.host = host
        self.claim = claim
        self.running = False
        self.cancel = threading.Event()
        self.progress = queue.Queue()
        self.deadline = requested + claim["remaining"]
        self.done = threading.Event()

    def watchdog(self):
        # A blocked cache fill, progress report or poll must not extend authorization.
        while not self.done.is_set():
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                self.cancel.set()
                return
            self.done.wait(min(remaining, 0.05))

    def event(self, action, **fields):
        sent = time.monotonic()
        body = dict(fields, action=action, assignment=self.claim["assignment"])
        try:
            reply = self.host.client.post("/api/worker/job", body)
        except WorkerError as error:
            if error.status == 401:
                self.host.cancel_all()
                self.host.stop.set()
            raise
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

    def execute(self, stack):
        payload = self.claim["payload"]
        model = payload.get("model")
        if self.claim["kind"] == "trial":
            reuse = "private"
        elif "data" in model:
            data = base64.b64decode(model["data"], validate=True)
            if hashlib.sha256(data).hexdigest() != model["sha256"]:
                raise ValueError
            files, reuse = {"model/policy.npz": (data, model["sha256"])}, "private"
        else:
            prepared = stack.enter_context(self.host.cache.prepare(model, cancel=self.cancel))
            files, reuse = prepared.files, prepared.reuse
        while not self.cancel.is_set():
            grant = self.event("start", reuse=reuse)
            if grant.get("stop"):
                break
            if grant.get("wait"):
                self.cancel.wait(0.25)
                if reuse != "private":
                    prepared.verify()
                continue
            remaining = self.deadline - time.monotonic()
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
        try:
            try:
                with ExitStack() as stack:
                    answer = self.execute(stack)
            finally:
                self.progress.put(None)
                monitor.join()
            if not self.cancel.is_set():
                self.event("finish", result=answer, cleaned=True)
                return
        except IsolationError as error:
            cleaned = error.cleaned
            if not cleaned or not self.host.box.adapters or not self.host.box.simulators:
                self.host.fault.set()
                self.host.cancel_all()
        except (WorkerError, ValueError):
            pass
        try:
            self.event("failure", cleaned=cleaned)
        except WorkerError:
            pass
