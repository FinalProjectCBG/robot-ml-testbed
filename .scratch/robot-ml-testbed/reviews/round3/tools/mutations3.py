"""Round 3 mutations. Re-planted round 2 REAL GAPs come from ../scratch/gaps.json; new ones (Z-*) below."""
import json
from pathlib import Path

RR = ["test_remote_security.py", "test_remote_machines.py", "test_remote_runs_review2.py", "test_fetch_safety.py",
      "test_proposal_safety.py", "test_remote_runs.py"]
RUNS = ["test_remote_runs.py", "test_remote_runs_ui.py", "test_remote_runs_review2.py", "test_remote_security.py",
        "test_ssh_runtime.py", "test_live_view_frames.py"]
CMD = ["test_command_approval.py", "test_command_safety.py", "test_fetch_safety.py", "test_remote_machines.py",
       "test_remote_security.py", "test_proposal_safety.py", "test_remote_runs_ui.py"]
UI = ["test_chat_ui.py", "test_remote_runs_ui.py", "test_command_approval.py", "test_fetch_safety.py",
      "test_live_view.py", "test_live_views.py", "test_live_view_frames.py", "test_command_safety.py"]
AGENT = ["test_proposal_safety.py", "test_chat_agent.py", "test_explain_report.py", "test_remote_runs_ui.py",
         "test_suggested_fixes.py", "test_remote_security.py", "test_remote_machines.py", "test_run_interview.py"]
SECRETS = ["test_secrets.py", "test_command_safety.py", "test_remote_runs_review2.py", "test_remote_security.py",
           "test_command_approval.py", "test_fetch_safety.py"]
PROC = ["test_process_limits.py", "test_model_process.py", "test_environment_process.py", "test_chat_ui.py",
        "test_model_types_as_processes.py"]
FRAMES = ["test_live_view_frames.py", "test_live_view.py", "test_live_views.py"]
BY_FILE = {"remote_read.py": RR, "remote_runs.py": RUNS, "remote_job.py": RUNS, "commands.py": CMD, "machines.py": CMD,
           "chat_ui.py": UI, "agent.py": AGENT, "secrets.py": SECRETS, "processes.py": PROC,
           "environment_process.py": PROC, "model_process.py": PROC, "frames.py": FRAMES,
           "run_interview.py": ["test_run_interview.py"]}

MUTATIONS = []
for g in json.loads((Path(__file__).parents[1] / "scratch" / "gaps.json").read_text()):
    MUTATIONS.append(dict(id=g["id"], file=g["file"], old=g["old"], new=g["new"], desc="R2 replant: " + g.get("why", g.get("desc", "")),
                          tests=BY_FILE[g["file"]], replant=True))

def Z(id, file, old, new, desc, tests=None):
    MUTATIONS.append(dict(id=id, file=file, old=old, new=new, desc=desc, tests=tests or BY_FILE[file]))

# --- machines.limited and the command card line / digest -------------------------------------------------------
Z("Z-M1", "machines.py", 'seconds = str(math.ceil(timeout + GRACE))', 'seconds = str(math.ceil(timeout + GRACE) * 10)',
  "limited: remote time limit 10x longer")
Z("Z-M2", "machines.py", 'then exec timeout -s KILL {seconds} sh -c {script}; "', 'then exec sh -c {script}; "',
  "limited: with `timeout` present, the command runs unlimited")
Z("Z-M3", "machines.py", '{seconds} sh -c {script}; else exec sh -c {script}; fi")',
  '{seconds} sh -c {script}; else exec sh -c {script}; fi") if False else f"sh -c {script}"',
  "limited returns a bare sh -c line (no limit at all)")
Z("Z-C1", "commands.py", 'line = self.machines[machine].limited(command, FETCH_TIMEOUT if fetch is not None else TIMEOUT)',
  'line = self.machines[machine].limited(command, TIMEOUT)', "a Fetch gets the 120 s command limit instead of FETCH_TIMEOUT")
Z("Z-C2", "commands.py", 'line = self.machines[machine].limited(command, FETCH_TIMEOUT if fetch is not None else TIMEOUT)',
  'line = self.machines[machine].limited(command, FETCH_TIMEOUT)', "a command gets the Fetch limit (3600 s)")
Z("Z-C3", "commands.py", 'line=line, digest=command_digest(machine, line),', 'line=line, digest=command_digest(machine, command),',
  "the approval digest covers the bare command, not the wrapped line")
Z("Z-C4", "commands.py", 'code, raw, cut = machine.run_command(proposal.line,', 'code, raw, cut = machine.run_command("sh -c " + shlex.quote(proposal.command),',
  "the approved command runs without its remote time limit wrapper")
Z("Z-C5", "commands.py", 'code, error = machine.run_command_to_file(proposal.line, to,', 'code, error = machine.run_command_to_file("sh -c " + shlex.quote(proposal.command), to,',
  "the Fetch runs without the remote time-limit wrapper")
Z("Z-U1", "chat_ui.py", '"line": command.line, "reason"', '"reason"', "the card no longer shows the exact wrapped line")
Z("Z-C6", "commands.py", 'return hashlib.sha256(f"{machine}\\n{command}".encode()).hexdigest()',
  'return hashlib.sha256(f"{command}".encode()).hexdigest()', "digest no longer covers the machine name")
# --- Fetch reader ------------------------------------------------------------------------------------------------
Z("Z-F1", "commands.py", 'handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)', 'handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK)',
  "Fetch reader follows a symlink")
Z("Z-F2", "commands.py", 'if not stat.S_ISREG(status.st_mode):\n    sys.exit', 'if False:\n    sys.exit',
  "Fetch reader reads a non-regular file (FIFO/device/folder)")
Z("Z-F3", "commands.py", 'if status.st_size > size:\n    sys.exit', 'if False:\n    sys.exit',
  "Fetch reader sends a file grown past the listed size")
Z("Z-F4", "commands.py", 'if status.st_size > size:\n    sys.exit', 'if status.st_size > size + 1024:\n    sys.exit',
  "Fetch reader allows 1 KiB over the listed size")
Z("Z-F5", "machines.py", 'if written + len(chunk) > max_bytes:', 'if written > max_bytes:',
  "this computer keeps one chunk past max_bytes")
Z("Z-F6", "machines.py", '        if over:\n            code, error = (code or 1),', '        if False:\n            code, error = (code or 1),',
  "an over-size Fetch still counts as success when the reader exits 0")
Z("Z-F7", "machines.py", '                        over.append(True)\n                        return stop()', '                        over.append(True)\n                        continue',
  "over the size: the chunk is dropped but reading/writing goes on")
Z("Z-F8", "commands.py", 'max_bytes=proposal.fetch["size"])', 'max_bytes=proposal.fetch["size"] * 2)',
  "this computer's byte cap is twice the listed size")
Z("Z-F9", "commands.py", 'return f"{shlex.quote(python)} -I -c {shlex.quote(FETCH_READER)} {shlex.quote(path)} {int(size)}"',
  'return f"{shlex.quote(python)} -I -c {shlex.quote(FETCH_READER)} {shlex.quote(path)} {int(size) * 1000}"',
  "the remote reader is told a size 1000x larger")
# --- symlink checks (too_wide / wide / outside) ------------------------------------------------------------------
Z("Z-R1", "remote_read.py", '    return path == os.sep or holds(home) or holds(keys) or inside(path, [keys])',
  '    return path == os.sep or holds(keys) or inside(path, [keys])', "wide(): home folder no longer refused")
Z("Z-R2", "remote_read.py", '    return path == os.sep or holds(home) or holds(keys) or inside(path, [keys])',
  '    return path == os.sep or holds(home) or holds(keys)', "wide(): a folder inside ~/.ssh no longer refused")
Z("Z-R3", "remote_read.py", '"outside": [given for given in paths if not inside(real(given), allowed)]}',
  '"outside": [given for given in paths if not inside(given, allowed)]}', "too_wide 'outside' judged on the given path, not resolved")
Z("Z-R4", "remote_read.py", '    allowed = [real(folder) for folder in folders]', '    allowed = [folder for folder in folders]',
  "too_wide: allowed folders not resolved")
Z("Z-R5", "remote_read.py", 'folders = [folder for folder in map(real, request["folders"]) if not wide(folder)]',
  'folders = [folder for folder in map(real, request["folders"])]', "an allowed folder that became a symlink to home/~/.ssh is still looked in")
Z("Z-R6", "remote_read.py", '{"refused": [given for given in paths if wide(real(given))],', '{"refused": [given for given in paths if wide(given)],',
  "refused judged on the given path, not resolved (symlink to ~ accepted)")
Z("Z-A1", "agent.py", '        return [path for path in paths if path in found["outside"] or not any(',
  '        return [path for path in paths if not any(', "the proposal ignores 'outside' from the machine (symlink leading out not listed)")
Z("Z-A2", "agent.py", '        if found["refused"]:\n            raise ValueError', '        if False:\n            raise ValueError',
  "a refused model location/output folder is accepted")
Z("Z-M4", "machines.py", 'return {"refused": sorted(set(refused + found["refused"]), key=paths.index), "outside": found["outside"]}',
  'return {"refused": sorted(set(refused), key=paths.index), "outside": found["outside"]}', "machine's own refused list dropped")
# --- secret blanking incl. escaped forms; stage events; live mirror ----------------------------------------------
Z("Z-S1", "secrets.py", 'for form in (value, repr(value)[1:-1], json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):',
  'for form in (value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):', "repr()-escaped form dropped")
Z("Z-S2", "secrets.py", 'for form in (value, repr(value)[1:-1], json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):',
  'for form in (value, repr(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):', "JSON ASCII-escaped form dropped")
Z("Z-S3", "commands.py", '    margin = 2 * max((len(form.encode()) for form in forms), default=0)', '    margin = 0',
  "no byte margin before the cut")
Z("Z-S4", "commands.py", '        output = output[:max(0, len(output) - (max(map(len, forms)) - 1))]', '        output = output',
  "the cut output's tail (possibly a split secret) is kept")
Z("Z-S5", "commands.py", 'output = output[:max(0, len(output) - (max(map(len, forms)) - 1))]',
  'output = output[:max(0, len(output) - (min(map(len, forms)) - 1))]', "tail drop uses the shortest form length")
Z("Z-S6", "commands.py", '    forms = [form for form, _ in redactor.pairs]', '    forms = [value for value in secret_store.read_all().values() if len(value) >= secret_store.MIN_LENGTH]',
  "back to raw values only (round-2 E3 bug: escaped length ignored)")
Z("Z-S7", "remote_runs.py", 'stage = lambda which, **data: progress("stage", self.redact(dict(data, stage=which, machine=self.machine.name)))',
  'stage = lambda which, **data: progress("stage", dict(data, stage=which, machine=self.machine.name))', "stage events not blanked")
Z("Z-S8", "remote_runs.py", 'handle.write(self.redact.text(chunk["text"]))', 'handle.write(chunk["text"])', "live mirror not blanked")
Z("Z-S9", "remote_runs.py", '        self.redact = Redactor(secrets)\n', '', "Redactor never given the secrets (stays empty)")
# --- step-log copy-back / drain / poll -----------------------------------------------------------------------------
Z("Z-D1", "remote_runs.py", '                if status.get("stage") == "done":\n                    self._drain(live_root, offsets)\n',
  '                if status.get("stage") == "done":\n', "no drain after done: step logs cut at the last poll")
Z("Z-D2", "remote_runs.py", '                if status.get("stage") == "failed":\n                    self._drain(live_root, offsets)\n',
  '                if status.get("stage") == "failed":\n', "no drain after failed")
Z("Z-D3", "remote_runs.py", '                if job["state"] in ENDED and not unsure:\n                    self._drain(live_root, offsets)\n',
  '                if job["state"] in ENDED and not unsure:\n', "no drain after a lost job")
Z("Z-D4", "remote_runs.py", '            if offsets == before:\n                return', '            if True:\n                return',
  "drain stops after one poll")
Z("Z-D5", "remote_runs.py", '                if failures >= LOST_CONTACT:\n                    raise', '                if failures >= 1:\n                    raise',
  "drain gives up at the first failed poll")
Z("Z-D6", "remote_job.py", '            while not end:  # a line longer', '            while False:  # a line longer',
  "a step-log line over MAX_POLL_BYTES stalls its log for good")
Z("Z-D7", "remote_job.py", '                    end = len(chunk) + more.index(b"\\n") + 1', '                    end = len(chunk) + more.index(b"\\n")',
  "long line sent without its newline (off by one)")
Z("Z-D8", "remote_job.py", '    lines = text[:text.rfind("\\n") + 1].splitlines()', '    lines = text.splitlines()',
  "stages: a half-written last line is read")
Z("Z-D9", "remote_job.py", '    answer["stages_to"] = len(lines)', '    answer["stages_to"] = len(answer["stages"]) + stages_from',
  "stages_to counts only good lines (bad line re-read / stage repeated)")
Z("Z-D10", "remote_job.py", 'if isinstance(entry, dict)]', 'if entry is not None]', "a JSON non-object stage line kept")
Z("Z-D11", "remote_runs.py", '                stages_read = polled["stages_to"]', '                stages_read += len(polled["stages"])',
  "back to counting only parsed stages")
Z("Z-D12", "remote_runs.py", "        return [step for step in steps if isinstance(step, dict)]", "        return [step for step in steps if step is not None]",
  "a non-object JSON step-log line kept in the report")
Z("Z-D13", "remote_runs.py", '                status = status if isinstance(status, dict) else {}', '',
  "a non-dict status.json raises")
# --- cancel on error -----------------------------------------------------------------------------------------------
Z("Z-K1", "remote_runs.py", '        except BaseException:  # following it broke here (a disk error, an interrupt): never leave the job running\n            self._cancel_quietly()\n',
  '        except BaseException:  # following it broke here (a disk error, an interrupt): never leave the job running\n',
  "a job is not cancelled when following it breaks here")
Z("Z-K2", "remote_runs.py", '            shutil.rmtree(live_root, ignore_errors=True)\n            raise', '            raise',
  "live mirror left behind when following breaks")
Z("Z-K3", "remote_runs.py", '        except BaseException:  # following it broke', '        except RuntimeFailure:  # following it broke',
  "only RuntimeFailure cancels the job (disk error / interrupt does not)")
Z("Z-K4", "remote_runs.py", '                    self._cancel_quietly()  # it may still be there', '                    pass  # it may still be there',
  "lost-contact: job never cancelled")
# --- announce (untrusted stage entries) ---------------------------------------------------------------------------
Z("Z-N1", "remote_runs.py", 'count = lambda value: isinstance(value, int) and not isinstance(value, bool) and value > 0',
  'count = lambda value: True', "stage number/of not checked")
Z("Z-N2", "remote_runs.py", 'and isinstance(status.get("name"), str)):', '):', "stage name type not checked")
Z("Z-N3", "remote_runs.py", 'shown = self.live_shown and isinstance(log, str) and STEP_LOG.fullmatch(log)',
  'shown = self.live_shown and isinstance(log, str)', "step_log in a stage not checked against STEP_LOG")
# --- safetensors ---------------------------------------------------------------------------------------------------
Z("Z-T1", "remote_read.py", 'if not isinstance(shape, list) or not all(type(d) is int and d >= 0 for d in shape):',
  'if not isinstance(shape, list):', "shape entries not checked as non-negative ints")
Z("Z-T2", "remote_read.py", 'if not isinstance(shape, list) or not all(type(d) is int and d >= 0 for d in shape):',
  'if not isinstance(shape, list) or not all(isinstance(d, int) and d >= 0 for d in shape):', "bool dims accepted (isinstance)")
Z("Z-T3", "remote_read.py", 'if not isinstance(shape, list) or not all(type(d) is int and d >= 0 for d in shape):',
  'if not isinstance(shape, list) or not all(type(d) is int for d in shape):', "negative dims accepted")
Z("Z-T4", "remote_read.py", '            if count > MAX_PARAMETERS:', '            if False:', "no parameter cap")
Z("Z-T5", "remote_read.py", 'MAX_PARAMETERS = 1 << 50', 'MAX_PARAMETERS = 1 << 70', "parameter cap raised")
Z("Z-T6", "remote_read.py", 'if not isinstance(shape, list) or not all', 'if not isinstance(shape, (list, str)) or not all',
  "a string shape passes the type check")
# --- untrusted marking -----------------------------------------------------------------------------------------------
Z("Z-X1", "agent.py", '"or retried on its own: nothing runs again unless the user approves it. The errors in the report data end "',
  '"or retried on its own: nothing runs again unless the user approves it."  # "',
  "explain prompt loses the untrusted-output paragraph (rest becomes dead string)")
Z("Z-X2", "agent.py", '"untrusted output written by the process itself, not the agent\'s advice):\\n"', '"):\\n"',
  "the missing-items note loses its untrusted marking")
Z("Z-X3", "agent.py", '"the report, with the end of its error output (untrusted output written by the process "\n                         "itself, not the agent\'s advice):\\n"',
  '"the report, with the end of its error output:\\n"', "the process-failure note loses its untrusted marking")
