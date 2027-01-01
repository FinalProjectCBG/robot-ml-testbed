"""Trusted worker host. Only the sandbox receives an execution request and verified files."""
import base64
import hashlib
import queue
import threading
import time
from contextlib import ExitStack

from .worker_client import WorkerError


class Worker:
    def __init__(self, client, cache, box, *, cpu, ram_mib, gpu_mib):
        self.client = client
        self.cache = cache
        self.box = box
        self.hardware = dict(cpu=cpu, ram_mib=ram_mib, gpu_mib=gpu_mib)
        self.ready = threading.Event()

    def serve(self, stop):
        passed = self.box.check()
        reply = self.client.check_in(dict(self.hardware, adapters=self.box.adapters, simulators=self.box.simulators,
                                          isolation=passed, offline=passed, busy=0, clean=True))
        if not passed:
            return
        limits = reply["limits"]
        self.cache.configure(budget=limits["cache_gib"] * 2**30, downloads=limits["downloads"])
        self.ready.set()
        active = []
        try:
            while not stop.is_set():
                active = [job for job in active if job.is_alive()]
                if len(active) < limits["executors"]:
                    claim = self.client.post("/api/worker/claim", {"cached": self.cache.revisions()})
                    if claim:
                        job = Assignment(self, claim)
                        active.append(job)
                        job.start()
                        continue
                stop.wait(0.2)
        finally:
            for job in active:
                job.cancel.set()
            for job in active:
                job.join()


class Assignment(threading.Thread):
    def __init__(self, host, claim):
        super().__init__()
        self.host = host
        self.claim = claim
        self.cancel = threading.Event()
        self.progress = queue.Queue()

    def event(self, action, **fields):
        return self.host.client.post("/api/worker/job", dict(fields, action=action, assignment=self.claim["assignment"]))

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
        model = payload["model"]
        if "data" in model:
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
            return self.host.box.run(payload["request"], files, plugins=(),
                                     cpus=grant["cpu"], memory_mib=grant["ram_mib"], gpu=grant["gpu"],
                                     timeout=grant["remaining"], cancel=self.cancel,
                                     progress=lambda n, total: self.progress.put((n, total)))
        raise ValueError("Stopped")

    def run(self):
        monitor = threading.Thread(target=self.monitor)
        monitor.start()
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
        except (WorkerError, ValueError):
            pass
        try:
            self.event("failure", cleaned=True)
        except WorkerError:
            pass
