"""Round 2 mutations. NEW ones in code changed since round 1, plus every round-1 MISSED mutation re-run
against the new tests (with wider test groups that include the round-1 fix tests)."""
import runpy
from pathlib import Path

SEC = ["test_remote_security.py", "test_command_safety.py", "test_proposal_safety.py", "test_process_limits.py",
       "test_live_view_frames.py"]
CMD = ["test_command_approval.py", "test_command_safety.py"]
UI = ["test_command_approval.py", "test_command_safety.py", "test_remote_machines.py", "test_remote_runs_ui.py",
      "test_run_interview.py", "test_chat_ui.py", "test_proposal_safety.py"]
MACH = ["test_remote_machines.py", "test_command_approval.py", "test_command_safety.py", "test_proposal_safety.py",
        "test_remote_security.py"]
READ = ["test_remote_machines.py", "test_remote_security.py", "test_proposal_safety.py", "test_command_safety.py",
        "test_remote_runs.py", "test_remote_runs_ui.py"]
RUNS = ["test_remote_runs.py", "test_remote_runs_ui.py", "test_remote_security.py", "test_ssh_runtime.py"]
PROC = ["test_model_process.py", "test_environment_process.py", "test_process_limits.py",
        "test_model_types_as_processes.py", "test_remote_security.py"]
INT = ["test_run_interview.py", "test_proposal_safety.py"]
AG = ["test_chat_agent.py"] + UI
FR = ["test_live_view_frames.py", "test_live_views.py", "test_live_view.py", "test_chat_ui.py", "test_remote_runs_ui.py"]
SECR = ["test_secrets.py"] + CMD + ["test_proposal_safety.py"]
REQ = ["test_environment_process.py", "test_remote_runs.py", "test_model_process.py", "test_request_seam.py",
       "test_run_interview.py"]

def M(id, file, old, new, tests, desc, timeout=420):
    return dict(id=id, file=file, old=old, new=new, tests=tests, desc=desc, timeout=timeout)

NEW = [
 # ---- commands.py (changed since round 1)
 M("N-C1","commands.py",'        proposal.state = "failed"\n','        proposal.state = "running"\n',CMD+["test_remote_runs_ui.py"],"a command that cannot be started stays 'running'"),
 M("N-C2","commands.py",'"note": blank_secrets(f"it could not be run: {error}")}','"note": f"it could not be run: {error}"}',CMD+["test_remote_runs_ui.py"],"could-not-run note not blanked"),
 M("N-C3","commands.py","    if cut and values:  # a value the byte cut split","    if False:  # a value the byte cut split",CMD,"split value at the byte cut not dropped"),
 M("N-C4","commands.py","    margin = 2 * max((len(v.encode())","    margin = 1 * max((len(v.encode())",CMD,"margin halved"),
 M("N-C5","commands.py","(max(map(len, values)) - 1))]","(max(map(len, values)) - 2))]",CMD,"drop one character too few after the byte cut (1 char of a value may show)"),
 M("N-C6","commands.py","margin = 2 * max((len(v.encode()) for v in values), default=0)","margin = 0",CMD,"no margin at all (round-1 C10, new code)"),
 M("N-C7","commands.py","    truncated = cut or len(output) > MAX_OUTPUT","    truncated = cut",CMD,"truncated ignores overflow (round-1 C8)"),
 M("N-C8","commands.py","    output = output[:MAX_OUTPUT]\n","    output = output\n",CMD,"output not cut to MAX_OUTPUT (round-1 C9)"),
 M("N-C9","commands.py","    except Exception as error:  # e.g. no ssh here","    except ZeroDivisionError as error:  # e.g. no ssh here",CMD+["test_remote_runs_ui.py"],"a start failure escapes (command never marked failed)"),
 # ---- secrets.py (new helper)
 M("N-S1","secrets.py","            yield from _texts(key)\n","",SECR,"named_in does not look in dict keys"),
 M("N-S2","secrets.py","    elif isinstance(data, (list, tuple)):","    elif False:",SECR,"named_in does not look in lists"),
 M("N-S3","secrets.py","if len(value) >= MIN_LENGTH and any(value in text for text in texts))","if len(value) > MIN_LENGTH and any(value in text for text in texts))",SECR,"named_in off by one on MIN_LENGTH"),
 M("N-S4","secrets.py","    elif isinstance(data, dict):\n        for key, item in data.items():","    elif False:\n        for key, item in data.items():",SECR,"named_in does not look in nested objects"),
 # ---- agent.py (changed)
 M("N-A1","agent.py","        named = secret_store.named_in(request)\n        if named:","        named = secret_store.named_in(request)\n        if False:",AG,"secret value in a proposed request accepted"),
 M("N-A2","agent.py","        named = secret_store.named_in(answers)\n        if named:","        named = secret_store.named_in(answers)\n        if False:",AG,"secret value in a run-interview answer accepted"),
 M("N-A3","agent.py","                refused = machine.too_wide(added)","                refused = []",AG,"home / '/' / ~/.ssh may join the read folders"),
 M("N-A4","agent.py","            if added:\n                identity_warnings.append(","            if False:\n                identity_warnings.append(",AG,"no warning listing folders approving adds"),
 M("N-A5","agent.py",'normpath(path).startswith(folder.rstrip("/") + "/")','normpath(path).startswith(folder)',AG,"sibling prefix folder counted as already allowed (not listed as joining)"),
 M("N-A6","agent.py",'f"approving would let the read-only tools look in: {blank_secrets(str(error))}") from None','f"approving would let the read-only tools look in: {str(error)}") from None',AG,"too_wide failure not blanked"),
 M("N-A7","agent.py","        self.machines[model[\"machine\"]].remember(*folders)","        pass",AG,"approved run's folders not remembered"),
 M("N-A8","agent.py","            if (self.machines or {}).get(request[\"model\"][\"machine\"]) is not None:\n                # where","            if False:\n                # where",AG,"joins_read_folders not in the approved text"),
 M("N-A9","agent.py","        except OutsideFolders:  # never looked at","        except KeyError:  # never looked at",AG,"outside-folder model reported as a failed look, not 'outside your folders'"),
 M("N-A10","agent.py",'        "data": blank_secrets(data),','        "data": data,',AG,"remote data to agent not blanked (round-1 A3)"),
 M("N-A11","agent.py","        self._approved.discard(proposal_id)","        pass",AG,"one approval, many runs (round-1 A2)"),
 # ---- machines.py (changed)
 M("N-MA1","machines.py","GRACE = 2  # seconds","GRACE = 100000  # seconds",MACH,"remote time limit far past the local one"),
 M("N-MA2","machines.py",'        return (f"if command -v timeout','        return f"exec sh -c {script}"\n        return (f"if command -v timeout',MACH,"no remote time limit at all"),
 M("N-MA3","machines.py","then exec timeout -s KILL {seconds} sh -c {script}; ","then exec timeout -s TERM {seconds} sh -c {script}; ",MACH,"remote timeout sends TERM, not KILL"),
 M("N-MA4","machines.py","        os.killpg(child.pid, signal.SIGKILL)","        child.kill()",MACH,"watchdog kills only the child, not its group"),
 M("N-MA5","machines.py","                try:\n                    os.killpg(process.pid, signal.SIGKILL)\n                except ProcessLookupError:\n                    pass\n                process.communicate()\n                return 255","                try:\n                    process.kill()\n                except ProcessLookupError:\n                    pass\n                process.communicate()\n                return 255",MACH,"read-only call timeout kills only ssh, not its group"),
 M("N-MA6","machines.py",'        refused = [path for path in paths if path.rstrip("/") in ("", "~")]  # known without asking','        refused = []  # known without asking',MACH,"client-side '/' and '~' refusal dropped"),
 M("N-MA7","machines.py",'            raise (OutsideFolders if data.get("outside") is True else ValueError)(data["error"])','            raise ValueError(data["error"])',MACH,"outside-folder error not told apart"),
 M("N-MA8","machines.py",'        return self.read("fingerprint", path)\n','        return self.read("fingerprint", path, folders=[path])\n',MACH+["test_run_interview.py"],"model identity looks outside the allowed folders (round-1 bug)"),
 M("N-MA9","machines.py",'        seconds = str(math.ceil(timeout + GRACE))','        seconds = str(math.ceil(timeout + GRACE) * 1000)',MACH,"remote limit 1000x"),
 M("N-MA10","machines.py",' or host.startswith("-"):',':',MACH,"host starting with '-' accepted (round-1 MA7)"),
 M("N-MA11","machines.py","                    kept.extend(chunk[:max(room, 0)])","                    kept.extend(chunk)",MACH,"command output uncapped in memory (round-1 MA4)"),
 M("N-MA12","machines.py","        if code == 0:\n            os.replace(partial, path)","        if code is not None:\n            os.replace(partial, path)",MACH+["test_remote_runs_ui.py"],"failed Fetch leaves the file (round-1 MA10)"),
 # ---- remote_read.py (changed)
 M("N-RR1","remote_read.py",'    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)','    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)',READ,"open_resolved follows symlinks (TOCTOU swap)"),
 M("N-RR2","remote_read.py","    entries = []\n    descriptor = open_resolved(path, folder=True)","    entries = []\n    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)",READ,"list opens by path (follows a swapped symlink)"),
 M("N-RR3","remote_read.py","    matches, more = [], 0\n    descriptor = open_resolved(folder, folder=True)","    matches, more = [], 0\n    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)",READ,"find opens by path (follows a swapped symlink)"),
 M("N-RR4","remote_read.py","    descriptor = open_resolved(path)\n    try:\n        status = os.fstat(descriptor)","    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)\n    try:\n        status = os.fstat(descriptor)",READ,"inspect opens by path (follows a swapped symlink)"),
 M("N-RR5","remote_read.py",'config = os.open("config.json", os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0), dir_fd=descriptor)','config = os.open("config.json", os.O_RDONLY | os.O_NONBLOCK, dir_fd=descriptor)',READ,"symlinked config.json read"),
 M("N-RR6","remote_read.py","        if stat.S_ISREG(status.st_mode) and status.st_size <= MAX_HEADER:","        if True:",READ,"config.json read when huge / not a file"),
 M("N-RR7","remote_read.py",'        inode = f"{status.st_dev}:{status.st_ino}"','        inode = "0"',READ,"file inode not in the fingerprint"),
 M("N-RR8","remote_read.py","        size, mtime_ns, ctime_ns = status.st_size, status.st_mtime_ns, status.st_ctime_ns","        size, mtime_ns, ctime_ns = status.st_size, status.st_mtime_ns, 0",READ,"file ctime not in the fingerprint"),
 M("N-RR9","remote_read.py",'{status.st_dev}:{status.st_ino}\\n".encode())','\\n".encode())',READ,"folder fingerprint omits its files' inodes"),
 M("N-RR10","remote_read.py","        ctime_ns = max((s.st_ctime_ns for s in stats), default=0)","        ctime_ns = 0",READ,"folder ctime not in the fingerprint"),
 M("N-RR11","remote_read.py",'CACHE_KEY = ("size", "mtime_ns", "inode", "ctime_ns")','CACHE_KEY = ("size", "mtime_ns")',READ,"hash cache keyed on size+mtime only (round-1 bug)"),
 M("N-RR12","remote_read.py","    if not (isinstance(entry, dict) and all(key in entry for key in CACHE_KEY)):\n        entry = None\n","    if not isinstance(entry, dict):\n        entry = None\n",READ,"old-format cache entry not treated as none (KeyError / flagged)"),
 M("N-RR13","remote_read.py"," or holds(keys) or inside(path, [keys]):"," or holds(keys):",READ,"a folder inside ~/.ssh may join"),
 M("N-RR14","remote_read.py",'        if path == os.sep or holds(home) or holds(keys)','        if path == os.sep or holds(keys)',READ,"home folder (or one holding it) may join"),
 M("N-RR15","remote_read.py","    for given in paths:\n        path = real(given)","    for given in paths:\n        path = os.path.normpath(os.path.expanduser(given))",READ,"too_wide does not resolve symlinks"),
 M("N-RR16","remote_read.py",'"after resolving symlinks and \'..\'", "outside": True})','"after resolving symlinks and \'..\'"})',READ,"outside flag dropped from the answer"),
 M("N-RR17","remote_read.py","        elif stat.S_ISREG(status.st_mode):\n            info = inspect_file(","        elif True:\n            info = inspect_file(",READ,"non-regular file (FIFO/device) read as a model file"),
 M("N-RR18","remote_read.py",'    if request["op"] == "too_wide":  # names no file','    if request["op"] == "too_wide_never":  # names no file',READ,"too_wide op falls into the folder check"),
 M("N-RR19","remote_read.py","MAX_ENTRIES = 500","MAX_ENTRIES = 50000",READ,"no listing cap (round-1 RR6)"),
 M("N-RR20","remote_read.py","    if not inside(path, folders):  # checked after resolving","    if not inside(path, folders + [os.path.expanduser('~')]):  # checked after resolving",READ,"home always allowed for looks"),
 # ---- remote_runs.py (changed)
 M("N-RU1","remote_runs.py",'STEP_LOG = re.compile(r"runs/[A-Za-z0-9_-][A-Za-z0-9._-]*/trace\\.jsonl")','STEP_LOG = re.compile(r".+")',RUNS,"any step-log name the machine sends is mirrored"),
 M("N-RU2","remote_runs.py",'STEP_LOG = re.compile(r"runs/[A-Za-z0-9_-]','STEP_LOG = re.compile(r"runs/[A-Za-z0-9._-]',RUNS,"step-log folder may be '..'"),
 M("N-RU3","remote_runs.py","STEP_LOG.fullmatch(relative)","STEP_LOG.match(relative)",RUNS,"step-log name only prefix-matched"),
 M("N-RU4","remote_runs.py",' or chunk.get("from") != offsets.get(relative, 0):',':',RUNS,"live mirror appends out-of-order chunks (round-1 RU8)"),
 M("N-RU5","remote_runs.py","            if os.path.islink(os.path.join(parent, name)):\n                return False","            if os.path.islink(os.path.join(parent, name)):\n                pass",RUNS,"code check allows symlinks"),
 M("N-RU6","remote_runs.py","    return digest.hexdigest() == want\n","    return True\n",RUNS,"code check always passes"),
 M("N-RU7","remote_runs.py",'            f"{self.code_check} || {{ echo \'the testbed code on this machine changed since it was sent\' >&2; exit 1; }}",','            "true",',RUNS,"job.sh runs cached code unchecked"),
 M("N-RU8","remote_runs.py",'        script = f"cd {shlex.quote(self.run_folder)} && exec {self.code_check} {command} {shlex.quote(self.run_folder)}"','        script = (f"cd {shlex.quote(self.run_folder)} && PYTHONPATH={self.code} PYTHONDONTWRITEBYTECODE=1 "\n                  f"exec {shlex.quote(self.machine.python)} -m testbed.remote_job {command} {shlex.quote(self.run_folder)}")',RUNS,"job calls (poll/collect) run cached code unchecked"),
 M("N-RU9","remote_runs.py",'                f"if ! {self.code_check}; then old=','                f"if [ ! -e \\"$root/code/{code_id}\\" ]; then old=',RUNS,"a changed cached copy is not replaced on upload"),
 M("N-RU10","remote_runs.py",'unsure = job["state"] == "unknown" or (job["state"] == "gone" and not job.get("final")\n                                                       and self.scheduler == "slurm")','unsure = job["state"] == "unknown"',RUNS,"a 'gone' blip on Slurm ends the run at once"),
 M("N-RU11","remote_runs.py","                unsure_polls = unsure_polls + 1 if unsure else 0","                unsure_polls = unsure_polls + 1 if unsure else unsure_polls",RUNS,"unsure polls not reset by a good one"),
 M("N-RU12","remote_runs.py","                if unsure and unsure_polls >= LOST_CONTACT:","                if unsure and unsure_polls > LOST_CONTACT:",RUNS,"one unsure poll too many before giving up"),
 M("N-RU13","remote_runs.py","                    try:  # it may still be there: never leave it queued or running\n                        self._job_call(\"cancel\", \"cancel\")","                    try:  # it may still be there: never leave it queued or running\n                        pass",RUNS,"given-up job not cancelled"),
 M("N-RU14","remote_runs.py",'                if job["state"] in ENDED and not unsure:','                if job["state"] in ENDED:',RUNS,"unsure 'gone' ends the run at once"),
 M("N-RU15","remote_runs.py","    seconds = math.ceil(seconds)","    seconds = int(seconds)",RUNS,"wall time rounded down (round-1 RU3)"),
 M("N-RU16","remote_runs.py","LOST_CONTACT = 3","LOST_CONTACT = 1",RUNS,"run given up after one failed poll (round-1 RU4)"),
 M("N-RU17","remote_runs.py",'                model["verified"] = expected["sha256"] == self.model["sha256"] and not self.model.get("changed")','                model["verified"] = True',RUNS,"hash mismatch still verified (round-1 RU6)"),
 M("N-RU18","remote_runs.py","            if self.model.get(\"changed\"):  # a hash was cached for this path, but the file is not the one hashed then\n                model[\"verified\"] = False","            if self.model.get(\"changed\"):  # a hash was cached for this path, but the file is not the one hashed then\n                pass",RUNS,"changed model still counted verified"),
 M("N-RU19","remote_runs.py","POLL_INTERVAL = 5  # seconds","POLL_INTERVAL = 600  # seconds",RUNS,"default poll every 10 minutes, not every few seconds"),
 M("N-RU20","remote_runs.py","            if path is None or not isinstance(chunk, dict)","            if not isinstance(chunk, dict)",RUNS,"live_path result ignored when None (crash vs skip)"),
 # ---- remote_job.py (changed)
 M("N-J1","remote_job.py","                if final in ALIVE:","                if False:",RUNS,"sacct says still alive, but job counted gone"),
 M("N-J2","remote_job.py","    if asked.returncode != 0:  # e.g. the controller","    if False:  # e.g. the controller",RUNS,"squeue failure read as 'gone'"),
 M("N-J3","remote_job.py",'    cache[found["path"]] = dict({key: found[key] for key in CACHE_KEY}, sha256=found["sha256"])','    cache[found["path"]] = {"size": found["size"], "mtime_ns": found["mtime_ns"], "sha256": found["sha256"]}',RUNS,"hash cache written without inode/ctime"),
 M("N-J4","remote_job.py",'                result = {"error": redact(error)}','                result = {"error": error}',RUNS,"scenario error not blanked (round-1 J1)"),
 M("N-J5","remote_job.py","json.dumps(_json_safe(self._redact(step))","json.dumps(_json_safe(step)",RUNS,"streamed step log not blanked (round-1 J2)"),
 M("N-J6","remote_job.py",'        end = chunk.rfind(b"\\n") + 1  # whole lines only','        end = len(chunk)  # whole lines only',RUNS,"poll returns partial lines (round-1 J3)"),
 M("N-J7","remote_job.py",'            os.killpg(int(job[4:]), signal.SIGTERM)','            os.kill(int(job[4:]), signal.SIGTERM)',RUNS,"cancel kills only the leader (round-1 J9)"),
 # ---- processes.py / model_process.py / environment_process.py
 M("N-P1","processes.py","            quoted = self._redact(line)[:200]","            quoted = line[:200]",PROC,"non-JSON answer quoted unblanked"),
 M("N-P2","processes.py","            quoted = self._redact(line)[:200]","            quoted = self._redact(line[:200])",PROC,"non-JSON answer cut before blanking (partial value)"),
 M("N-P3","processes.py","        for process in running:\n            process._kill()","        for process in running:\n            pass",PROC+["test_chat_ui.py","test_remote_runs_ui.py"],"stop_all kills nothing"),
 M("N-P4","processes.py","                started._kill()\n","                pass\n",PROC,"process started during a cancel is left running"),
 M("N-P5","processes.py",'                process.stdin.write(json.dumps({"kind": "close"}) + "\\n")','                pass',PROC,"close message never sent"),
 M("N-P6","processes.py","                os.killpg(self._process.pid, signal.SIGKILL)","                self._process.kill()",PROC,"kill only the shell (round-1 P3)"),
 M("N-P7","processes.py","    if unknown:\n        raise ValueError(f\"'time_limits' has unknown fields","    if False:\n        raise ValueError(f\"'time_limits' has unknown fields",PROC,"unknown time limit names accepted (round-1 P2)"),
 M("N-MP1","model_process.py",'        if left is not None and left < self.limits["step"]:','        if False:',PROC,"scenario limit not used when shorter than step (round-1 MP1)"),
 M("N-MP2","model_process.py","        if left is not None and left <= 0:","        if left is not None and left < -1000:",PROC,"no immediate stop past the scenario limit (round-1 MP2)"),
 M("N-MP3","model_process.py",'            return self._ask(message, left, "scenario", self.limits["scenario"])','            return self._ask(message, self.limits["step"], "scenario", self.limits["scenario"])',PROC,"near the scenario limit, a full step limit is waited"),
 M("N-MP4","model_process.py",'    elif "output_folder" in spec:','    elif False:',PROC+["test_remote_runs.py"],"output_folder on a local model accepted (round-1 MP7)"),
 M("N-E1","environment_process.py","        if left <= 0:","        if left < -1000:",PROC,"environment: no stop past the scenario limit"),
 M("N-E2","environment_process.py",'        if left < self.limits["step"]:','        if False:',PROC,"environment: scenario limit not used when shorter than step"),
 M("N-E3","environment_process.py","            raise StartupFailure(redact(str(failure))) from None","            raise StartupFailure(str(failure)) from None",PROC+["test_remote_runs.py"],"hello probe failure not blanked (round-1 E4)"),
 M("N-E4","environment_process.py",'    if "machine" in spec and not (isinstance(spec["machine"], str) and spec["machine"]):','    if False:',PROC+["test_remote_runs.py"],"empty environment machine accepted (round-1 E5)"),
 M("N-E5","environment_process.py","and self.action_space in ACTION_SPACES and _count(size)","and self.action_space in ACTION_SPACES and size is not None",PROC,"hello joint_count not validated (round-1 E1)"),
 # ---- chat_ui.py / frames
 M("N-U1","chat_ui.py","PNG_FRAME.fullmatch(frame)","PNG_FRAME.match(frame)",FR,"frame prefix-matched (trailing text allowed)"),
 M("N-U2","chat_ui.py","            frame = frame if isinstance(frame, str) and PNG_FRAME.fullmatch(frame) else None","            frame = frame if isinstance(frame, str) else None",FR,"any frame text given to the page"),
 M("N-U3","chat_ui.py",'PNG_FRAME = re.compile(r"data:image/png;base64,','PNG_FRAME = re.compile(r"data:image/[a-z]+;base64,',FR,"any image/* data URL allowed"),
 M("N-U4","chat_ui.py","MAX_TRACE_STEPS = 5000","MAX_TRACE_STEPS = 50000000",FR,"step log not capped"),
 M("N-U5","chat_ui.py",'        return blank_secrets({"machines": [','        return ({"machines": [',UI,"Machines panel not blanked (round-1 U2)"),
 M("N-U6","chat_ui.py",'            raise RuntimeError(blank_secrets(str(error))) from None','            raise RuntimeError(str(error)) from None',UI,"Survey-again error not blanked (round-1 U4)"),
 M("N-U7","chat_ui.py",'            return blank_secrets(machine.survey())','            return machine.survey()',UI,"Survey-again result not blanked"),
 M("N-U8","chat_ui.py",'if self.form is None or form_id != self.form["id"]:','if self.form is None:',UI,"stale form id accepted (round-1 U7)"),
 M("N-U9","chat_ui.py","        while (Path(run[\"folder\"]) / to).exists():","        while False:",UI,"second Fetch overwrites the first (round-1 U9)"),
 M("N-U10","chat_ui.py",'            if proposal.fetch is None:  # the agent\'s command','            if True:  # the agent\'s command',UI,"rejected Fetch told to the agent (round-1 U11)"),
 M("N-U12","chat_ui.py","            if not (remote or local):\n","            if False:\n",UI,"cancel allowed for a run on another runtime (round-1 U10, new code)"),
 M("N-I1","run_interview.py","(isinstance(value, str) and value in machines)","isinstance(value, str)",INT+["test_chat_agent.py"],"unregistered machine accepted as an answer (round-1 I13)"),
 M("N-U11","chat_ui.py",'        return blank_secrets({"id": command.id','        return ({"id": command.id',UI,"command card not blanked (round-1 U1)"),
]

OLD = runpy.run_path(str(Path(__file__).resolve().parents[2] / "round1" / "tools" / "mutations.py"))["MUTATIONS"]
MISSED_R1 = {"C1", "C11", "C15", "C16", "A4", "I1", "I4", "I6", "I7", "I11", "I12", "I14", "I16", "I17", "R4", }
WIDE = {"commands.py": CMD + ["test_remote_runs_ui.py"], "chat_ui.py": UI, "agent.py": AG, "run_interview.py": INT + ["test_chat_agent.py"],
        "request.py": REQ, "remote_read.py": READ}
RERUN = [dict(m, id="R1-" + m["id"], tests=WIDE.get(m["file"], m["tests"]), desc=m["desc"] + " (round-1 missed, re-run)", timeout=420)
         for m in OLD if m["id"] in MISSED_R1]

MUTATIONS = NEW + RERUN
