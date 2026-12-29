"""A run on a registered remote machine, through its scheduler and output folder.

The runtime stays SSH; the scheduler belongs to the remote machine (Slurm, or none). A request
runs here when its model lives on a remote machine:

    "model": {"path": "/data/models/policy.npz",          # on the machine, read in place, never copied
              "machine": "lab-gpu",                        # a registered remote machine
              "output_folder": "/scratch/me/testbed-runs", # where each run writes its own folder
              "launch_recipe": {"setup": [...], "start": "...", "resources": {"gpus": 1, "memory": "16G"}},
              "time_limits": {"start_up": 300, "step": 5, "job_wall_time": 3600}},
    "runtime": {"name": "ssh", "machine": "lab-gpu"}

The testbed's code is copied to the machine once (by content hash, as for the SSH runtime). Each
run writes `<output folder>/<run id>/` there: the job's input without secrets, the step logs,
standard error, the report and any large files (testbed/remote_job.py). With Slurm the job is
submitted with the recipe's resources and the job wall time (required on a machine with a
scheduler); without one it starts directly over SSH, in the background. Either way the
testbed then polls the run folder over short SSH calls every few seconds, never one held
open: the job's state, its stage, and the new lines of each step log, which are mirrored to
`live/` in the local output folder as the job writes them, so that little is left to copy at
the end. At the end the results and step logs are copied back (the page draws them only then),
and the other files that the run wrote are listed with their remote path and size. Secrets
reach the job only through its environment, on stdin of the submit call.

If the request names a simulator added as a folder, that folder is sent whole into the run folder, as
`simulator/`, and no other added simulator is. Each time it is started there, its folder must still be what the
testbed loaded here.
"""
import dataclasses
import hashlib
import io
import json
import math
import posixpath
import re
import secrets as random
import shlex
import shutil
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from .processes import StartupFailure
from .remote_read import as_sha256
from .runner import ResultRecord
from .runtimes import RuntimeFailure, ScenarioError, _record
from .secrets import Redactor

REMOTE_ROOT = '"$HOME/.cache/robot-testbed"'
POLL_INTERVAL = 5  # seconds between polls of the run folder
SIMULATOR_FOLDER = "simulator"  # in the run folder: the added simulator that the request names
LOCATION_FIELDS = ("machine", "output_folder")
RESOURCES = {"gpus": "--gres=gpu:{}", "memory": "--mem={}", "cpus": "--cpus-per-task={}",
             "partition": "--partition={}", "account": "--account={}", "qos": "--qos={}"}
CALL_TIMEOUT = 120  # seconds for one short call (submit, poll, collect)
DRAIN_PAUSE = 0.2  # seconds between the polls that copy the step logs back once the job has ended
MAX_LINE_BYTES = 16 << 20  # a step-log line longer than this (sent in pieces) is left out of the copy, and marked
LOST_CONTACT = 3  # polls in a row that cannot reach the machine before the run is given up
# Run THERE before the cached testbed code is used: `CODE_CHECK <folder> <digest>` exits 0 only if the folder holds
# exactly the files uploaded (no more, no symlinks), each with the content sent; a model run there as the same user
# could change them. `CODE_CHECK <folder> <digest> <command> <run folder>` then runs testbed.remote_job in the same
# Python, from that folder, only if the check passed. With just "worker" it runs the plain SSH batch instead.
CODE_CHECK = """import hashlib, os, sys
root, want = sys.argv[1], sys.argv[2]

def same():
    if os.path.islink(root) or not os.path.isdir(root):
        return False
    found = []
    for parent, folders, files in os.walk(root):
        for name in folders + files:
            if os.path.islink(os.path.join(parent, name)):
                return False
        found += [os.path.relpath(os.path.join(parent, name), root).replace(os.sep, "/") for name in files]
    digest = hashlib.sha256()
    for relative in sorted(found):
        with open(os.path.join(root, relative), "rb") as handle:
            digest.update(relative.encode() + b"\\0" + hashlib.sha256(handle.read()).hexdigest().encode() + b"\\n")
    return digest.hexdigest() == want

ok = same()
if len(sys.argv) == 3:
    sys.exit(0 if ok else 1)
if not ok:
    sys.stderr.write("the testbed code on this machine changed since it was sent; it is not run\\n")
    sys.exit(3)
import runpy
sys.dont_write_bytecode = True
sys.path.insert(0, root)
sys.argv = ["remote_job"] + sys.argv[3:]
module = "testbed.worker" if sys.argv[1:] == ["worker"] else "testbed.remote_job"
runpy.run_module(module, run_name="__main__", alter_sys=True)
"""
STEP_LOG = re.compile(r"runs/[A-Za-z0-9_-][A-Za-z0-9._-]*/trace\.jsonl")
MODIFIED = re.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")  # as remote_read.fingerprint writes it
ENDED = {"gone", "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "NODE_FAIL", "OUT_OF_MEMORY", "PREEMPTED",
         "BOOT_FAIL", "DEADLINE", "REVOKED", "SPECIAL_EXIT"}


SKIPPING = object()  # MachineJob.partial: the rest of an over-long line is being skipped


def _json_or_none(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def _of_type(value, annotation):
    """Whether a value read back from JSON fits a ResultRecord field's simple type (int, float, bool, str, list)."""
    name = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    if name == "bool":
        return isinstance(value, bool)
    if name == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name in ("str", "list"):
        return isinstance(value, {"str": str, "list": list}[name])
    return True  # "object": any JSON value


def is_remote(spec):
    return isinstance(spec, dict) and "machine" in spec


def job_dut(spec):
    """A model record as the job sees it: on its own machine, so without where it lives."""
    if not is_remote(spec):
        return spec
    spec = {key: value for key, value in spec.items() if key not in LOCATION_FIELDS}
    spec["time_limits"] = {key: value for key, value in spec["time_limits"].items() if key != "job_wall_time"}
    return spec


def code_digest(code_files):
    """The digest CODE_CHECK computes there, of the code files as they are sent."""
    digest = hashlib.sha256()
    for relative, path in sorted((Path(relative).as_posix(), path) for path, relative in code_files):
        digest.update(relative.encode() + b"\0" + hashlib.sha256(Path(path).read_bytes()).hexdigest().encode() + b"\n")
    return digest.hexdigest()


def live_path(live_root, relative):
    """Where a step log the machine names is mirrored: only runs/<scenario folder>/trace.jsonl (as
    remote_job.step_log_folder names them) inside `live_root`, else None. The name is the machine's: not trusted."""
    if not (isinstance(relative, str) and STEP_LOG.fullmatch(relative)):
        return None
    return Path(live_root) / relative


def wall_time(seconds):
    """Seconds as Slurm's --time: [days-]hours:minutes:seconds."""
    seconds = math.ceil(seconds)
    days, rest = divmod(seconds, 86400)
    text = f"{rest // 3600:02d}:{rest % 3600 // 60:02d}:{rest % 60:02d}"
    return f"{days}-{text}" if days else text


def sbatch_options(recipe, job_wall_time, run_folder, run_id):
    resources = dict(recipe.get("resources") or {})
    unknown = set(resources) - set(RESOURCES)
    if unknown:
        raise ValueError(f"launch_recipe.resources has {', '.join(sorted(unknown))}, which Slurm is not asked for "
                         f"(resources: {', '.join(RESOURCES)}; the job wall time is time_limits.job_wall_time)")
    options = [f"--job-name=robot-testbed-{run_id}", f"--chdir={run_folder}", f"--output={run_folder}/job.out",
               f"--error={run_folder}/job.err", f"--time={wall_time(job_wall_time)}", "--export=ALL"]
    return options + [RESOURCES[key].format(resources[key]) for key in RESOURCES if key in resources]


class MachineJob:
    """One request's run on a remote machine: upload, submit, poll, copy back."""

    def __init__(self, runtime, machine, scheduler, poll_interval, timeout):
        self.runtime, self.machine, self.scheduler = runtime, machine, scheduler
        self.poll_interval, self.timeout = poll_interval, timeout
        self.run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + random.token_hex(3)
        self.run_folder = None
        self.job = None
        self.files = []
        self.sent = []  # the files of an added simulator, by their path in the run folder
        self.notes = []  # for the report
        self.model = None  # {"sha256", "fingerprint", "changed"} as the job took them, once they are read back
        self.hash_unreadable = False  # the job ran, but what the run folder holds as the model's hash is not one
        self.environment = None  # what the environment process declared in its first hello in the job, if there is one
        self.live_root = None
        self.redact = Redactor({})
        self.over = False  # the job is known to have ended, or was sent cancel
        self.cancel = threading.Event()  # Cancel run
        self.partial = {}  # per step log: the start of a line sent in pieces, until its end comes

    # --- calls ---------------------------------------------------------------------

    def _call(self, script, what, input=None, timeout=CALL_TIMEOUT):
        code, out, err = self.machine.call(script, timeout=timeout, input=input)
        if code == 255:
            raise RuntimeFailure(f"cannot reach {self.machine.name} ({self.machine.host}) over SSH: "
                                 f"{err or 'ssh exited with 255'}")
        if code != 0:
            raise RuntimeFailure(f"the {what} on {self.machine.name} failed: {err or f'exit status {code}'}")
        return out

    def _job_call(self, command, what, data=None):
        """Call testbed/remote_job.py on the machine with `data` as JSON on stdin; returns its JSON answer."""
        script = f"cd {shlex.quote(self.run_folder)} && exec {self.code_check} {command} {shlex.quote(self.run_folder)}"
        out = self._call(script, what, input=json.dumps(data or {}).encode())
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise RuntimeFailure(f"the {what} on {self.machine.name} gave no answer: {out[-500:]!r}") from None

    # --- the run -------------------------------------------------------------------

    def _upload(self, configs, secret_names, model, folder, environment_needs=None, simulator=None):
        """Send the testbed's code (once per version) and write the run folder: the job's input and script, and the
        folder of an added `simulator`."""
        code_files = self.runtime._code_files()
        code_id = self.runtime._code_id(code_files)
        self.code = f"\"$HOME/.cache/robot-testbed/code/{code_id}\""
        self.code_check = (f"{shlex.quote(self.machine.python)} -I -c {shlex.quote(CODE_CHECK)} {self.code} "
                           f"{code_digest(code_files)}")
        # The copy there is used only if it is still exactly what was sent; else it is sent again.
        missing = self._call(f"{self.code_check} || echo missing", "connection check")
        if missing.strip():
            bundle = Path(folder) / "code.tar.gz"
            with tarfile.open(bundle, "w:gz") as tar:
                for path, relative in code_files:
                    tar.add(path, arcname=f"code/{code_id}/{relative}", recursive=False)
            script = (
                f"set -e; root={REMOTE_ROOT}; mkdir -p \"$root/code\"; "
                "stage=$(mktemp -d \"$root/.upload.XXXXXX\"); trap 'rm -rf \"$stage\"' EXIT; tar -xzf - -C \"$stage\"; "
                f"if ! {self.code_check}; then old=$(mktemp -d \"$root/.old.XXXXXX\"); "
                f"if [ -e \"$root/code/{code_id}\" ]; then mv \"$root/code/{code_id}\" \"$old/\"; fi; "
                f"mv \"$stage/code/{code_id}\" \"$root/code/{code_id}\"; rm -rf \"$old\"; fi"
            )
            self._call(script, "upload", input=bundle.read_bytes(), timeout=self.timeout)
        job = {"configs": configs, "secret_names": sorted(secret_names), "model_path": model["path"],
               "scheduler": self.scheduler}
        if getattr(self.runtime, "expected_model", None):
            job["expected_model"] = self.runtime.expected_model
        if environment_needs is not None:  # the job hears the environment process's hello before anything runs
            job["environment_needs"] = list(environment_needs)
        script = "\n".join([
            "#!/bin/sh",
            f"cd {shlex.quote(self.run_folder)} || exit 1",
            f"{self.code_check} || {{ echo 'the testbed code on this machine changed since it was sent' >&2; exit 1; }}",
            f"ROBOT_TESTBED_CODE={self.code}; export ROBOT_TESTBED_CODE",
            f"PYTHONPATH={self.code} PYTHONDONTWRITEBYTECODE=1 exec {shlex.quote(self.machine.python)} "
            f"-m testbed.remote_job run {shlex.quote(self.run_folder)}", ""])
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            for name, text in (("job.json", json.dumps(job, indent=2)), ("job.sh", script)):
                data = text.encode()
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
                tar.addfile(info, io.BytesIO(data))
            if simulator is not None:
                try:
                    tar.add(simulator, arcname=SIMULATOR_FOLDER)
                except OSError as error:  # it was there when the run began
                    raise RuntimeFailure(f"the simulator's folder could not be sent: {error}") from error
                self.sent = [name for name in tar.getnames() if name.startswith(f"{SIMULATOR_FOLDER}/")]
        output = shlex.quote(posixpath.dirname(self.run_folder))
        self._call(f"set -e; mkdir -p {output}; mkdir {shlex.quote(self.run_folder)}; "
                   f"tar -xzf - -C {shlex.quote(self.run_folder)}", "run folder", input=buffer.getvalue(),
                   timeout=CALL_TIMEOUT if simulator is None else self.timeout)

    def run(self, configs, secrets, run_folder=None, progress=None, cancel=None, environment_needs=None):
        """Run the batch on the machine. Returns (record or exception, step log) per configuration."""
        progress = progress or (lambda kind, data: None)
        cancel = self.cancel = cancel or threading.Event()
        model = configs[0]["dut"]
        self.run_folder = posixpath.join(model["output_folder"], self.run_id)
        job_configs = [dict(config, dut=job_dut(config["dut"]),
                            **({"reference": dict(config["reference"], dut=job_dut(config["reference"]["dut"]))}
                               if config.get("reference") else {}))
                       for config in configs]
        simulator = (configs[0].get("environment_process") or {}).get("folder")  # an added one; the same for them all
        if simulator is not None:
            there = posixpath.join(self.run_folder, SIMULATOR_FOLDER)
            job_configs = [dict(config, environment_process=dict(config["environment_process"], folder=there))
                           for config in job_configs]
        names = [config["name"] for config in configs]
        # The step logs as they grow, copied back a poll at a time: in the local output folder's live/ (or a
        # temporary folder). The report's step logs are made from them at the end.
        live_root = Path(run_folder) / "live" if run_folder is not None else Path(tempfile.mkdtemp(prefix="robot-testbed-live-"))
        self.live_root = live_root
        # What the run folder holds (stage names, Slurm's reasons, step logs) is blanked of secrets here, as the
        # report is: the model there has them in its environment and can write them into that folder.
        self.redact = Redactor(secrets)
        stage = lambda which, **data: progress("stage", self.redact(dict(data, stage=which, machine=self.machine.name)))
        with tempfile.TemporaryDirectory(prefix="robot-testbed-ssh-") as folder:
            stage("uploading", run_folder=self.run_folder)
            self._upload(job_configs, secrets, model, folder, environment_needs, simulator)
            if cancel.is_set():
                self.over = True
                raise RuntimeFailure("the run was cancelled by the user before its job was started")
            order = {"env": dict(secrets), "sbatch": None}
            if self.scheduler == "slurm":
                self._note_resources(model, configs[0].get("environment_process") or {})
                order["sbatch"] = sbatch_options(model["launch_recipe"], model["time_limits"]["job_wall_time"],
                                                 self.run_folder, self.run_id)
            try:
                submitted = self._job_call("submit", "job submission", order)
            except BaseException as error:  # its answer was lost (the connection dropped, or it timed out): the job
                self._cancel_quietly()  # may have started there all the same, so it is sent cancel
                self.over = True
                if self.live_root is not None and run_folder is None:
                    shutil.rmtree(self.live_root, ignore_errors=True)
                if not isinstance(error, RuntimeFailure):
                    raise
                raise RuntimeFailure(f"{error}; the job may have been started in {self.run_folder} on "
                                     f"{self.machine.name} before its answer was lost: it was sent cancel") from None
        if "error" in submitted:
            raise RuntimeFailure(f"Slurm on {self.machine.name} refused the job: {submitted['error']}")
        self.job = submitted.get("job") or f"pid {submitted.get('pid')}"
        try:
            ended = self._follow(configs, names, live_root, stage, cancel, model)
        except BaseException:  # following it broke here (a disk error, an interrupt): never leave the job running
            self._cancel_quietly()
            shutil.rmtree(live_root, ignore_errors=True)
            raise
        if not self.over:  # following ended while the job may still run (e.g. lost contact): never leave it running
            self._cancel_quietly()
        stage("copying back")
        collected = self._job_call("collect", "copy back", {"count": len(configs), "names": names,
                                                              "sent": self.sent})
        self.files, self.environment = collected["files"], collected.get("environment")
        self.model = self._hashed(collected.get("model"))
        self.hash_unreadable = self.model is None and (collected.get("model") is not None or any(
            result is not None for result in collected["results"]))  # the job hashes the model before any scenario
        results = []
        for index, (config, result) in enumerate(zip(configs, collected["results"])):
            trace = self._trace(live_root, index, config["name"])
            if result is None:
                results.append((RuntimeFailure(ended or "the job ended before this scenario ran"), trace))
            else:
                results.append((self._result(result, index, config["name"]), trace))
        return results

    def _note_resources(self, model, process):
        """The job is one for the model and its simulator, and only the model's recipe says what to ask Slurm for."""
        asked = model["launch_recipe"].get("resources") or {}
        wanted = (process.get("launch_recipe") or {}).get("resources") or {}
        left = [f"{key}: {value}" for key, value in sorted(wanted.items()) if asked.get(key) != value]
        if left:
            self.notes.append(
                f"Slurm was not asked for what the launch recipe of '{process['name']}' names under 'resources' "
                f"({', '.join(left)}): the job gets the resources in the model's launch recipe, so state there what "
                "both need")

    @staticmethod
    def _hashed(found):
        """The model's hash and fingerprint from model.json as read back, or None if it holds no hash. The file is in
        the run folder, which the model can write: only what the job writes there is taken from it."""
        sha256 = as_sha256(found.get("sha256")) if isinstance(found, dict) else None
        if sha256 is None:
            return None
        modified = found.get("modified")
        fingerprint = {key: found[key] for key in ("size", "mtime_ns") if type(found.get(key)) is int}
        if isinstance(modified, str) and MODIFIED.fullmatch(modified):
            fingerprint["modified"] = modified
        return {"sha256": sha256, "fingerprint": fingerprint, "changed": found.get("changed") is True}

    def _result(self, result, index, name):
        """A scenario's result.json as read back: its record, or ScenarioError. The file is in the run folder, which
        the model can write: one that is not what the job writes makes the scenario an error that says so."""
        from .remote_job import step_log_folder

        if (isinstance(result, dict) and set(result) == {"error", "startup_role"}
                and isinstance(result["error"], str) and result["startup_role"] in ("model", "reference", "environment")):
            return StartupFailure(result["error"], result["startup_role"])
        if isinstance(result, dict) and set(result) == {"error"} and isinstance(result["error"], str):
            return ScenarioError(result["error"])
        if isinstance(result, dict) and set(result) == {"record"} and isinstance(result["record"], dict):
            record = result["record"]
            violations = record.get("violations")
            if isinstance(violations, list) and all(isinstance(v, dict) for v in violations) \
                    and all(_of_type(record[field.name], field.type) for field in dataclasses.fields(ResultRecord)
                            if field.name in record):
                try:
                    return _record(record)
                except (TypeError, ValueError, KeyError):
                    pass
        return ScenarioError(f"the result of scenario '{name}' in the run folder on {self.machine.name} "
                             f"({step_log_folder(index, name)}/result.json) is not one the job writes, so it is not "
                             "used (the model under test can write in that folder)")

    def _trace(self, live_root, index, name):
        from .remote_job import step_log_folder

        path = live_root / step_log_folder(index, name) / "trace.jsonl"
        if not path.exists():
            return []
        # The step log is in the run folder, which the model can write: a line that is not a step is skipped.
        steps = [_json_or_none(line) for line in path.read_text().splitlines()]
        return [step for step in steps if isinstance(step, dict)]

    def _mirror(self, live_root, logs, offsets):
        for relative, chunk in logs.items():
            path = live_path(live_root, relative)
            if path is None or not isinstance(chunk, dict) or not isinstance(chunk.get("text"), str) \
                    or not isinstance(chunk.get("to"), int) or chunk.get("from") != offsets.get(relative, 0):
                continue
            offsets[relative] = chunk["to"]
            # A line longer than a poll sends comes in pieces: they are joined here, and only whole lines are written
            # (a secret is never split between two). One longer than MAX_LINE_BYTES is left out, with a note.
            text = chunk["text"]
            if self.partial.get(relative) is SKIPPING:
                if "\n" not in text:
                    continue
                text = text[text.index("\n") + 1:]
                self.partial.pop(relative)
            lines, _, rest = (self.partial.pop(relative, "") + text).rpartition("\n")
            written = lines + "\n" if _ else ""
            if len(rest) > MAX_LINE_BYTES:
                self.partial[relative] = SKIPPING
                written += json.dumps({"phase": "note", "note": f"a step-log line over {MAX_LINE_BYTES} bytes was left "
                                       f"out of this copy; it stays in the run folder on {self.machine.name}"}) + "\n"
            elif rest:
                self.partial[relative] = rest
            # Each line is blanked of secrets once decoded, as the report's steps are: a secret written in a JSON
            # escape the text forms miss is caught too. A line that is not JSON is not a step and is not mirrored.
            steps = [_json_or_none(line) for line in written.splitlines()]
            written = "".join(json.dumps(self.redact(step)) + "\n" for step in steps if step is not None)
            if written:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a") as handle:
                    handle.write(written)

    def _follow(self, configs, names, live_root, stage, cancel, model):
        """Poll the run folder until the job is done, lost, cancelled or over its time. Returns why it ended
        early (None if it finished)."""
        offsets, stages_read, queued, failures, unsure_polls = {}, 0, None, 0, 0
        limit = model["time_limits"].get("job_wall_time")
        deadline = time.monotonic() + limit if limit and self.scheduler != "slurm" else None
        while True:
            try:
                polled = self._job_call("poll", "poll", {"offsets": offsets, "stages_from": stages_read})
                failures = 0
            except RuntimeFailure as error:
                failures += 1
                if failures >= LOST_CONTACT:
                    return f"lost contact with {self.machine.name} while the job ran ({error}); the job may still " \
                           f"be running in {self.run_folder}"
                polled = None
            if polled is not None:
                self._mirror(live_root, polled["logs"], offsets)
                job, status = polled["job"], polled.get("status")
                status = status if isinstance(status, dict) else {}  # status.json is in the run folder: data
                if not status and job["state"] == "PENDING":  # waiting for Slurm to start it: say so, and again if the wait changes
                    wait = {key: job[key] for key in ("start", "reason") if key in job}
                    if wait != queued:
                        queued = wait
                        stage("queued", job=self.job, **({"wait": wait} if wait else {}))
                for entry in polled["stages"]:  # every stage the job went through, even between two polls
                    self._announce(stage, entry)
                stages_read = polled["stages_to"]
                # status.json is in the run folder, which the model can write: it says how the job ended only once
                # the machine (Slurm, or the job's process) no longer has the job running.
                self.over = job["state"] in ENDED
                if self.over and status.get("stage") == "done":
                    self._drain(live_root, offsets)
                    return None
                if self.over and status.get("stage") == "failed":
                    self._drain(live_root, offsets)
                    return f"the job on {self.machine.name} failed: {status.get('error')}"
                # Slurm not answering for the job, or no longer listing it with no word on how it ended, may be a
                # passing blip: the job counts as lost only when that holds for LOST_CONTACT polls in a row.
                unsure = job["state"] == "unknown" or (job["state"] == "gone" and not job.get("final")
                                                       and self.scheduler == "slurm")
                unsure_polls = unsure_polls + 1 if unsure else 0
                if unsure and unsure_polls >= LOST_CONTACT:
                    self._cancel_quietly()  # it may still be there: never leave it queued or running
                    self.over = True
                    if job["state"] == "unknown":
                        return (f"Slurm on {self.machine.name} could not say how job {self.job} stands "
                                f"({job.get('detail')}), {unsure_polls} times in a row; it was cancelled, but may "
                                f"still be queued in Slurm; its run folder is {self.run_folder}")
                    return self._lost(job)
                if job["state"] in ENDED and not unsure:
                    self._drain(live_root, offsets)
                    return self._lost(job)
            if cancel.is_set():
                self._job_call("cancel", "cancel")
                self.over = True
                return f"the run was cancelled by the user (job {self.job} on {self.machine.name})"
            if deadline is not None and time.monotonic() > deadline:
                self._job_call("cancel", "cancel")
                self.over = True
                return f"the job on {self.machine.name} did not finish within its job wall time of {limit} s"
            cancel.wait(self.poll_interval)

    def _drain(self, live_root, offsets):
        """The job has ended: poll on until each step log is copied up to the size it had at the first of these polls
        (a poll sends about MAX_POLL_BYTES of each), so the step logs copied back are whole. A process the model left
        behind may still write to them: what it adds later is not waited for. A short pause comes between polls, and
        Cancel run stops the copy."""
        failures, ends = 0, None
        while True:
            try:
                polled = self._job_call("poll", "copy back of the step logs", {"offsets": offsets, "stages_from": 0})
            except RuntimeFailure:
                failures += 1
                if failures >= LOST_CONTACT:
                    raise
                if self.cancel.wait(self.poll_interval):
                    return
                continue
            failures, before = 0, dict(offsets)
            if ends is None:
                sizes = polled.get("sizes")
                ends = {key: value for key, value in sizes.items() if isinstance(value, int)} \
                    if isinstance(sizes, dict) else {}
            self._mirror(live_root, polled["logs"], offsets)
            if offsets == before or all(offsets.get(relative, 0) >= end for relative, end in ends.items()):
                return
            if self.cancel.wait(DRAIN_PAUSE):
                return

    def _cancel_quietly(self):
        """Cancel the job if it may still be there, saying nothing if that fails (the caller's error says why)."""
        try:
            self._job_call("cancel", "cancel")
        except Exception:  # unreachable, or its answer is not one
            pass

    def _announce(self, stage, status):
        """Say the stage a polled stages.jsonl entry names. The file is in the run folder, which the model can
        write: an entry that is not one the job writes is not said."""
        count = lambda value: isinstance(value, int) and not isinstance(value, bool) and value > 0
        if status.get("stage") == "starting":
            stage("starting", job=self.job)
        elif (status.get("stage") == "scenario" and count(status.get("number")) and count(status.get("of"))
              and isinstance(status.get("name"), str)):
            # No step log: the page shows a run's progress only, and its results once the run has ended (ticket 55).
            stage("scenario", number=status["number"], of=status["of"], name=status["name"])

    def _lost(self, job):
        final = job.get("final") or (job["state"] if job["state"] != "gone" else None)
        if self.scheduler == "slurm":
            how = f"ended as {final}" if final else "is no longer known to Slurm"
            return f"Slurm job {self.job} on {self.machine.name} {how} before the run finished (lost or killed)"
        return f"the job on {self.machine.name} ({self.job}) ended before the run finished (killed or crashed)"

    def complete_report(self, report):
        """Add what only the job knows: the model's hash taken there, and the files left in the run folder."""
        report["notes"].extend(self.notes)
        model = report.get("model") or {}
        if self.model:
            model["sha256"], model["fingerprint"] = self.model["sha256"], self.model["fingerprint"]
            expected = ((report.get("request") or {}).get("metadata") or {}).get("model_identity") or {}
            if expected.get("sha256"):  # the proposal showed a hash: the model is verified if it is still that
                model["verified"] = expected["sha256"] == self.model["sha256"] and not self.model["changed"]
                if not model["verified"]:
                    report["notes"].append(
                        f"the model's hash ({self.model['sha256']}) is not the one the proposal showed "
                        f"({expected['sha256']}): this run is not verified as that model")
            if self.model["changed"]:  # a hash was cached for this path, but the file is not the one hashed then
                model["verified"] = False
                report["notes"].append(
                    f"the model at {model['path']} on {self.machine.name} changed since its hash was cached (its "
                    "size, modification time, inode or status-change time differ): it was hashed again "
                    f"({self.model['sha256']}), and this run is not verified as the model of earlier runs")
        elif self.hash_unreadable:
            report["notes"].append(
                f"the model's hash could not be read: the run folder on {self.machine.name} does not hold the one the "
                "job wrote there (model.json; the model under test can write in that folder), so this run is not "
                "verified as any version of the model")
        report["remote_files"] = [dict(entry, machine=self.machine.name) for entry in self.files]

    def keep_report(self, report):
        """Write the finished report into the run folder on the machine, and drop the local live mirror."""
        try:
            if self.job is not None:
                self._job_call("report", "report copy", report)
        finally:
            if self.live_root is not None:
                shutil.rmtree(self.live_root, ignore_errors=True)
