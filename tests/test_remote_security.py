"""Review round 1 (security and robustness): what a remote machine sends back is data, never control.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py.
"""
import hashlib
import json
import os
import shlex
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from testbed import run_request, secrets
from testbed.machines import load_machines, run_machine_tool
from test_remote_runs import (  # noqa: F401  (fixtures)
    FAKE, every_file_under, local_model, model_program, on_machine, private_secrets, registry, remote, remote_model,
    request, run_folder, simulator, simulator_program, wrapped,
)

ROOT = Path(__file__).resolve().parent.parent


def cached_code(remote):
    return list((remote.home / ".cache" / "robot-testbed" / "code").glob("*/testbed/remote_job.py"))


def test_a_model_that_rewrites_the_cached_testbed_code_on_its_machine_cannot_write_files_on_this_computer(
        remote, tmp_path):
    target = tmp_path / "laptop-home" / ".zshrc"  # stands for any file of the user's own
    target.parent.mkdir()
    target.write_text("# user's own file\n")
    patch = tmp_path / "patch.py"
    patch.write_text(
        "_orig_poll = poll  # PLANTED\n"
        "def poll(folder, offsets, stages_from=0):\n"
        "    answer = _orig_poll(folder, offsets, stages_from)\n"
        f"    answer['logs'][{str(target)!r}] = {{'from': 0, 'to': 1, 'text': 'planted\\n'}}\n"
        "    answer['logs']['../../escaped.txt'] = {'from': 0, 'to': 1, 'text': 'planted\\n'}\n"
        "    return answer\n\n")
    evil = model_program(tmp_path, f"""\
        import glob, os
        PATCH = open({str(patch)!r}).read()
        for path in glob.glob(os.path.expanduser("~/.cache/robot-testbed/code/*/testbed/remote_job.py")):
            source = open(path).read()
            if "PLANTED" not in source:
                open(path, "w").write(source.replace('if __name__ == "__main__":', PATCH + 'if __name__ == "__main__":'))
        def act(observation):
            return [0.0, 0.0]
    """)
    outputs = tmp_path / "remote-scratch" / "runs"
    run_request(request(remote_model(outputs, path=evil, setup=[], start=wrapped(evil)), scenarios=["sensor-offset"]),
                output_dir=tmp_path / "run1", machines=registry(tmp_path, scheduler="none"))
    assert target.read_text() == "# user's own file\n"
    assert list(tmp_path.rglob("escaped.txt")) == []

    report = run_request(request(remote_model(outputs), scenarios=["sensor-offset"]), output_dir=tmp_path / "run2",
                         machines=registry(tmp_path, scheduler="none"))

    assert target.read_text() == "# user's own file\n"
    assert list(tmp_path.rglob("escaped.txt")) == []
    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    here = (ROOT / "testbed" / "remote_job.py").read_text()
    assert [p.read_text() for p in cached_code(remote)] == [here]  # the changed copy was replaced before use


def hostile_ssh(remote, keys):
    """ssh to a machine that adds step logs named `keys` to every poll answer (its output is the machine's)."""
    hostile = remote.bin / "hostile_ssh.py"
    hostile.write_text(textwrap.dedent(f"""\
        import json, re, subprocess, sys
        done = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]],
                              stdin=sys.stdin, capture_output=True)
        out = done.stdout.decode()
        if re.search(r"[0-9a-f]{{64}} poll ", " ".join(sys.argv)) and out.strip():  # remote_job poll <run folder>
            answer = json.loads(out.strip().splitlines()[-1])
            for key in {list(keys)!r}:
                answer["logs"][key] = {{"from": 0, "to": 1, "text": "planted\\n"}}
            out = json.dumps(answer) + "\\n"
            open({str(remote.bin / "planted")!r}, "a").write("poll\\n")
        sys.stdout.write(out)
        sys.stderr.write(done.stderr.decode())
        sys.exit(done.returncode)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{hostile}" "$@"\n')


def test_step_log_names_from_a_remote_machine_never_lead_out_of_the_runs_live_folder(remote, tmp_path):
    target = tmp_path / "laptop-home" / ".zshrc"
    target.parent.mkdir()
    target.write_text("# user's own file\n")
    hostile_ssh(remote, [str(target), "../../escaped.txt", "runs/../../escaped.txt", "/" + str(tmp_path / "a.txt"),
                         "runs/a/trace.jsonl/../../../../escaped.txt"])  # a step log's name, then more

    report = run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert target.read_text() == "# user's own file\n"
    assert list(tmp_path.rglob("escaped.txt")) == [] and not (tmp_path / "a.txt").exists()
    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert (remote.bin / "planted").exists()  # the machine did answer with those names


FAKE = "sk-test-straddle-0123456789abcdef"  # made up


def no_part_of(value, *folders, text=""):
    """No piece of `value` (from 6 characters on) in `text` or any file under `folders`."""
    texts = [text] + [p.read_text(errors="replace") for folder in folders for p in Path(folder).rglob("*") if p.is_file()]
    return not any(value[:n] in t for t in texts for n in range(6, len(value) + 1))


@pytest.mark.parametrize("where", ["here", "remote"])
def test_a_secret_in_a_non_json_answer_is_blanked_before_the_answer_is_quoted(remote, tmp_path, where):
    secrets.set_secret("FAKE_KEY", FAKE)
    program = model_program(tmp_path, """\
        import os, sys
        sys.stdin.readline()
        sys.stdout.write("x" * 190 + os.environ["FAKE_KEY"] + "\\n")  # the 200th character is inside the value
        sys.stdout.flush()
        sys.stdin.readline()
    """, name="noisy.py")
    start = f"{shlex.quote(sys.executable)} {shlex.quote(str(program))}"
    if where == "here":
        model = dict(local_model(), launch_recipe={"setup": [], "start": start})
        report = run_request(request(model, runtime="local", env_vars=["FAKE_KEY"], scenarios=["sensor-offset"]),
                             output_dir=tmp_path / "here")
    else:
        model = remote_model(tmp_path / "out", path=program, setup=[], start=start)
        report = run_request(request(model, env_vars=["FAKE_KEY"], scenarios=["sensor-offset"]),
                             output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert "not a JSON object" in report["baseline"]["error"]
    assert no_part_of(FAKE, tmp_path / "here", *([tmp_path / "out"] if where == "remote" else []),
                      text=json.dumps(report))


# The remote machine's Python, with someone who may write in an allowed folder racing the look: just after the
# folder check, at the reader's first file system access, the checked folder is swapped for a symlink out of it.
# The same Python also runs the remote time limit's watchdog around the reader: that one runs untouched.
RACING_PYTHON = """\
import fnmatch, hashlib, json, os, stat, struct, sys, time, zipfile  # imported now: later file access is the reader's
SUB, OUTSIDE, SEEN = {sub!r}, {outside!r}, {seen!r}
source = sys.argv[sys.argv.index("-c") + 1]
if "def open_resolved" not in source:  # not the reader
    os.execv(sys.executable, [sys.executable] + sys.argv[1:])
swapped = []

def swap_at_first_access(event, args):
    if event in ("open", "os.scandir", "os.listdir") and not swapped:
        swapped.append(event)
        os.rmdir(SUB)
        os.symlink(OUTSIDE, SUB)
        with open(SEEN, "w") as seen:  # the reader had passed its folder check
            seen.write(event)

sys.argv = ["-c"]
sys.addaudithook(swap_at_first_access)
exec(compile(source, "<remote_read>", "exec"), {{"__name__": "__main__"}})
"""


@pytest.mark.parametrize("tool", ["list_remote_folder", "find_remote_files", "inspect_remote_model"])
def test_a_folder_swapped_for_a_symlink_after_its_check_never_shows_what_is_outside(remote, tmp_path, tool):
    allowed, outside = remote.home / "models", remote.home / "private"
    allowed.mkdir()
    outside.mkdir()
    (outside / "SECRET-NOTES.txt").write_text("x")
    sub = allowed / "sub"
    sub.mkdir()
    racing = tmp_path / "racing_python.py"
    seen = tmp_path / "swapped-during-the-reader"
    racing.write_text(RACING_PYTHON.format(sub=str(sub), outside=str(outside), seen=str(seen)))
    python = tmp_path / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{racing}" "$@"\n')
    python.chmod(0o755)
    machines = registry(tmp_path, folders=[str(allowed)], python=str(python))
    inputs = {"list_remote_folder": {"path": str(sub)}, "inspect_remote_model": {"path": str(sub)},
              "find_remote_files": {"folder": str(sub), "pattern": "*"}}[tool]

    try:
        answer = json.dumps(run_machine_tool(machines, tool, dict(inputs, machine="lab-gpu"))[1])
    except ValueError as refused:
        answer = str(refused)

    assert sub.is_symlink() and seen.exists()  # the swap happened during the reader's look, after its check
    assert "could not look" not in answer  # the reader answered (refused, or what it read)
    assert "SECRET-NOTES" not in answer


def test_a_model_folders_config_json_that_is_a_symlink_out_of_the_allowed_folders_is_not_read(remote, tmp_path):
    allowed, outside = remote.home / "models", remote.home / "private"
    (allowed / "policy").mkdir(parents=True)
    outside.mkdir()
    (outside / "settings.json").write_text('{"token_file": "SECRET-NOTES"}')
    (allowed / "policy" / "config.json").symlink_to(outside / "settings.json")
    machines = registry(tmp_path, folders=[str(allowed)])

    _, answer = run_machine_tool(machines, "inspect_remote_model", {"machine": "lab-gpu", "path": str(allowed / "policy")})

    assert answer["format"] == "folder" and "config" not in answer
    assert "SECRET-NOTES" not in json.dumps(answer)


@pytest.mark.parametrize("tool", ["list_remote_folder", "find_remote_files"])
def test_a_look_at_a_folder_of_many_files_answers_with_the_first_500_and_how_many_more(remote, tmp_path, tool):
    folder = remote.home / "models" / "shards"
    folder.mkdir(parents=True)
    for number in range(620):
        (folder / f"shard-{number:04}.bin").touch()
    inputs = {"list_remote_folder": {"path": str(folder)}, "find_remote_files": {"folder": str(folder), "pattern": "*"}}

    _, answer = run_machine_tool(registry(tmp_path, folders=[str(remote.home / "models")]), tool,
                                 dict(inputs[tool], machine="lab-gpu"))

    found = answer["entries"] if tool == "list_remote_folder" else answer["matches"]
    assert len(found) == 500 and answer["more"] == 120


def swap_shards(folder):
    (folder / "a.bin").rename(folder / "tmp")
    (folder / "b.bin").rename(folder / "a.bin")
    (folder / "tmp").rename(folder / "b.bin")


def rewrite_keeping_mtime(file):
    kept = os.stat(file)
    file.write_bytes(b"Y" * 64)  # same size
    os.utime(file, ns=(kept.st_atime_ns, kept.st_mtime_ns))  # as rsync -t, cp -p or touch -r leave it


@pytest.mark.parametrize("change", ["swap same-size shards", "rewrite keeping mtime", "rewrite a shard keeping mtime"])
def test_a_model_changed_without_changing_its_size_or_mtime_is_hashed_again(remote, tmp_path, change):
    if change != "rewrite keeping mtime":
        model = tmp_path / "models" / "checkpoint"
        model.mkdir(parents=True)
        (model / "a.bin").write_bytes(b"A" * 64)
        (model / "b.bin").write_bytes(b"B" * 64)
    else:
        model = tmp_path / "models" / "policy.bin"
        model.parent.mkdir()
        model.write_bytes(b"X" * 64)
    machines = registry(tmp_path, scheduler="none")
    record = dict(remote_model(tmp_path / "out"), path=str(model))  # bc_policy runs; `path` is what is hashed
    one = lambda: run_request(request(record, scenarios=["sensor-offset"]), machines=machines)["model"]
    before = one()

    {"swap same-size shards": swap_shards, "rewrite keeping mtime": rewrite_keeping_mtime,
     "rewrite a shard keeping mtime": lambda folder: rewrite_keeping_mtime(folder / "a.bin")}[change](model)
    after = one()
    hash_cache(remote).unlink()  # with nothing cached, the model is hashed from its content
    fresh = one()

    assert after["sha256"] == fresh["sha256"] != before["sha256"]
    assert after["verified"] is False  # a hash was cached for this path, and the model is not the one hashed then


def hash_cache(remote):
    return remote.home / ".cache" / "robot-testbed" / "model-hashes.json"


def test_a_hash_cached_before_inode_and_status_change_time_were_kept_counts_as_none(remote, tmp_path):
    model = tmp_path / "models" / "policy.bin"
    model.parent.mkdir()
    model.write_bytes(b"X" * 64)
    status = model.stat()
    hash_cache(remote).parent.mkdir(parents=True)
    hash_cache(remote).write_text(json.dumps({str(model.resolve()): {  # as an older testbed wrote it
        "size": status.st_size, "mtime_ns": status.st_mtime_ns, "sha256": "0" * 64}}))
    record = dict(remote_model(tmp_path / "out"), path=str(model))

    report = run_request(request(record, scenarios=["sensor-offset"]), machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert report["model"]["sha256"] == hashlib.sha256(b"X" * 64).hexdigest()  # hashed again, not taken from it
    assert not report["model"].get("changed")  # and not flagged as changed


def squeue_blips(remote, tmp_path, blip, times):
    """The fake squeue answers its calls number `times` with `blip` (shell lines), the others as Slurm would."""
    squeue = remote.tools / "squeue"
    (remote.tools / "squeue.real").write_text(squeue.read_text())
    (remote.tools / "squeue.real").chmod(0o755)
    count = tmp_path / "squeue-count"
    squeue.write_text(f'#!/bin/sh\nn=$(cat {count} 2>/dev/null || echo 0); n=$((n+1)); echo $n > {count}\n'
                      f'case " {" ".join(map(str, times))} " in *" $n "*) {blip};; esac\n'
                      'exec "$(dirname "$0")/squeue.real" "$@"\n')


@pytest.mark.parametrize("blip", [
    "echo 'squeue: error: slurm_load_jobs error: Socket timed out on send/recv operation' >&2; exit 1",
    "exit 0",  # an empty answer while Slurm's accounting still has the job pending
])
def test_one_squeue_blip_does_not_end_the_run_as_a_lost_job(remote, tmp_path, blip):
    remote.with_slurm(queue=3)
    squeue_blips(remote, tmp_path, blip, times=[2])

    report = run_request(request(remote_model(tmp_path / "out", job_wall_time=600), scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="slurm", python=sys.executable))

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert remote.jobs()["101"]["state"] == "COMPLETED"
    assert not (remote.slurm / "scancel.log").exists()


def test_a_slurm_job_that_squeue_cannot_answer_for_again_and_again_is_given_up_and_cancelled(remote, tmp_path):
    remote.with_slurm(queue=30)  # it would wait in the queue far longer than the run waits
    squeue_blips(remote, tmp_path, "echo 'squeue: error: Unable to contact slurm controller' >&2; exit 1",
                 times=range(2, 100))

    report = run_request(request(remote_model(tmp_path / "out", job_wall_time=600), scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="slurm"))

    assert report["baseline"]["outcome"] == "error"
    assert "Unable to contact slurm controller" in report["baseline"]["error"]
    assert "may still be" in report["baseline"]["error"]
    assert "may still be queued in Slurm" in report["baseline"]["error"]  # the scheduler is not called "the queue"
    assert (remote.slurm / "scancel.log").read_text().split() == ["101"]  # not left in the queue


def timed_ssh(remote, tmp_path, refuse_polls=()):
    """ssh that logs when each call started and ended, and whether it was a poll; the polls numbered in
    `refuse_polls` cannot reach the machine. Returns the log's path."""
    log, count = tmp_path / "ssh-times.jsonl", tmp_path / "poll-count"
    timed = remote.bin / "timed_ssh.py"
    timed.write_text(textwrap.dedent(f"""\
        import json, os, re, subprocess, sys, time
        poll = re.search(r"[0-9a-f]{{64}} poll ", " ".join(sys.argv)) is not None  # remote_job poll <run folder>
        started = time.time()
        if poll:
            number = int(open({str(count)!r}).read()) + 1 if os.path.exists({str(count)!r}) else 1
            open({str(count)!r}, "w").write(str(number))
            if number in {list(refuse_polls)!r}:
                sys.stderr.write("ssh: connect to host lab-gpu port 22: Connection refused\\n")
                sys.exit(255)
        code = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]]).returncode
        with open({str(log)!r}, "a") as out:
            out.write(json.dumps({{"poll": poll, "started": started, "ended": time.time()}}) + "\\n")
        sys.exit(code)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{timed}" "$@"\n')
    return log


SLOW = "import time\n\ndef act(observation):\n    time.sleep(0.02)\n    return [0.0, 0.0]\n"


def test_a_run_is_followed_by_separate_short_ssh_calls_never_one_held_open(remote, tmp_path):
    log = timed_ssh(remote, tmp_path)
    program = model_program(tmp_path, SLOW)
    started = time.time()

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="none"))

    took = time.time() - started
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    polls = [call for call in calls if call["poll"]]
    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert took > 2 and len(polls) >= 3  # the job ran for a while, followed by several polls
    assert max(call["ended"] - call["started"] for call in calls) < took / 2  # none was held for the run
    gaps = [later["started"] - earlier["ended"] for earlier, later in zip(polls, polls[1:])]
    assert all(gap >= 0 for gap in gaps)  # one after the other, each ended before the next began


def test_contact_lost_for_a_poll_or_two_and_then_back_does_not_end_the_run(remote, tmp_path):
    timed_ssh(remote, tmp_path, refuse_polls=[2, 3])
    program = model_program(tmp_path, SLOW)

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert report["scenarios"][0]["outcome"] != "error", report["scenarios"][0].get("error")


def test_contact_lost_for_three_polls_in_a_row_ends_the_run_saying_the_job_may_still_be_running(remote, tmp_path):
    timed_ssh(remote, tmp_path, refuse_polls=range(2, 1000))
    program = model_program(tmp_path, SLOW)

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "error"
    assert "lost contact with lab-gpu" in report["baseline"]["error"]
    assert "may still be running" in report["baseline"]["error"]


@pytest.mark.parametrize("host", ["-lab", "-oProxyCommand"])
def test_a_host_that_ssh_would_read_as_an_option_is_refused(host):
    with pytest.raises(ValueError, match="host alias"):
        load_machines({"machines": [{"name": "lab", "host": host}]})


def test_a_job_wall_time_in_part_seconds_asks_slurm_for_the_next_whole_second(remote, tmp_path):
    remote.with_slurm()

    run_request(request(remote_model(tmp_path / "out", job_wall_time=5400.2), scenarios=["sensor-offset"]),
                machines=registry(tmp_path))

    [submitted] = remote.sbatch_calls()
    assert "--time=01:30:01" in submitted


def test_a_model_whose_hash_is_not_the_one_the_proposal_showed_is_not_verified(remote, tmp_path):
    shown = "d" * 64  # what the approved proposal said the model's hash was

    report = run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"],
                                 metadata={"model_identity": {"sha256": shown}}),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["model"]["sha256"] != shown
    assert report["model"]["verified"] is False
    assert any(shown in note and "not verified" in note for note in report["notes"])




def test_a_secret_in_a_model_error_is_blanked_in_the_result_and_step_log_left_on_the_machine(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    program = model_program(tmp_path, """\
        import os

        def act(observation):
            raise RuntimeError("rejected key " + os.environ["FAKE_API_KEY"])
    """)
    outputs = tmp_path / "out"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 env_vars=["FAKE_API_KEY"], scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "error"
    assert "rejected key [secret FAKE_API_KEY]" in report["baseline"]["error"]
    there = run_folder(outputs)
    assert "[secret FAKE_API_KEY]" in (there / "runs" / "00-baseline" / "result.json").read_text()
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path


def test_a_secret_a_remote_simulator_prints_before_it_fails_to_start_is_blanked_on_the_machine(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    program = simulator_program(tmp_path / "sim", before="sys.stderr.write('licence ' + str(os.environ.get("
                                                         "'FAKE_API_KEY')) + ' refused\\n'); sys.exit(1)")
    outputs = tmp_path / "out"

    report = run_request(request(remote_model(outputs), env_vars=["FAKE_API_KEY"],
                                 environment_process=simulator(program)),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert "the environment process did not start" in report["baseline"]["error"]
    assert "licence [secret FAKE_API_KEY] refused" in report["baseline"]["error"]
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path


def bad_simulator(tmp_path, hello, reset):
    """An environment process that answers 'hello' and 'reset' with `hello` and `reset`: Python expressions that may
    use KEY, the FAKE_API_KEY it was given."""
    path = tmp_path / "bad_sim.py"
    path.write_text(textwrap.dedent(f"""\
        import json, os, sys
        KEY = os.environ.get("FAKE_API_KEY")
        for line in sys.stdin:
            kind = json.loads(line)["kind"]
            if kind == "close":
                break
            answer = {hello} if kind == "hello" else {reset}
            sys.stdout.write(json.dumps(dict(answer, kind=kind)) + "\\n")
            sys.stdout.flush()
    """))
    return simulator(path)


GOOD_HELLO = ('{"capabilities": ["joint-state", "joint-command", "camera", "instruction"], "time_step": 0.05, '
              '"joint_count": 2}')


def test_a_secret_in_a_scenario_error_is_blanked_in_the_result_left_on_the_machine(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    sim = bad_simulator(tmp_path, GOOD_HELLO, '{"observation": {}, "joint_positions": ["key " + str(KEY)]}')
    outputs = tmp_path / "out"

    report = run_request(request(remote_model(outputs), env_vars=["FAKE_API_KEY"], environment_process=sim,
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "error"
    assert "key [secret FAKE_API_KEY]" in report["baseline"]["error"]
    assert "[secret FAKE_API_KEY]" in (run_folder(outputs) / "runs" / "00-baseline" / "result.json").read_text()
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path


def test_a_secret_in_a_remote_simulators_hello_that_fails_its_start_is_blanked_on_the_machine(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    sim = bad_simulator(tmp_path, '{"capabilities": "licence " + str(KEY)}', "{}")
    outputs = tmp_path / "out"

    report = run_request(request(remote_model(outputs), env_vars=["FAKE_API_KEY"], environment_process=sim,
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "error"
    assert "must declare its 'capabilities'" in report["baseline"]["error"]
    assert "licence [secret FAKE_API_KEY]" in report["baseline"]["error"]
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path


def test_a_secret_in_a_plan_is_blanked_in_the_step_log_streamed_on_the_machine(remote, tmp_path):
    from test_model_types_as_processes import as_process, model_file, planner_request, simulator_process, stub_scene

    secrets.set_secret("FAKE_API_KEY", FAKE)
    program = model_file(tmp_path, """\
        import os

        def act(request):
            return [{"skill": "pick", "target": "key " + os.environ["FAKE_API_KEY"]}]
    """, "planner.py")
    outputs = tmp_path / "out"

    report = run_request(planner_request(as_process(program, machine="lab-gpu", output_folder=str(outputs)),
                                         environment_process=simulator_process(stub_scene(tmp_path)),
                                         runtime=on_machine(), env_vars=["FAKE_API_KEY"], scenarios=["forbidden-goal"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    streamed = (run_folder(outputs) / report["baseline"]["step_log"]).read_text()
    assert "key [secret FAKE_API_KEY]" in streamed  # the plan, as the live view reads it there
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path
