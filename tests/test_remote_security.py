"""Review round 1 (security and robustness): what a remote machine sends back is data, never control.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py.
"""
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
from testbed.machines import run_machine_tool
from test_remote_runs import (  # noqa: F401  (fixtures)
    local_model, model_program, private_secrets, registry, remote, remote_model, request, wrapped,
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
        import json, subprocess, sys
        done = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]],
                              stdin=sys.stdin, capture_output=True)
        out = done.stdout.decode()
        if "remote_job poll" in " ".join(sys.argv) and out.strip():
            answer = json.loads(out.strip().splitlines()[-1])
            for key in {list(keys)!r}:
                answer["logs"][key] = {{"from": 0, "to": 1, "text": "planted\\n"}}
            out = json.dumps(answer) + "\\n"
        sys.stdout.write(out)
        sys.stderr.write(done.stderr.decode())
        sys.exit(done.returncode)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{hostile}" "$@"\n')


def test_step_log_names_from_a_remote_machine_never_lead_out_of_the_runs_live_folder(remote, tmp_path):
    target = tmp_path / "laptop-home" / ".zshrc"
    target.parent.mkdir()
    target.write_text("# user's own file\n")
    hostile_ssh(remote, [str(target), "../../escaped.txt", "runs/../../escaped.txt", "/" + str(tmp_path / "a.txt")])

    report = run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert target.read_text() == "# user's own file\n"
    assert list(tmp_path.rglob("escaped.txt")) == [] and not (tmp_path / "a.txt").exists()
    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")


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
RACING_PYTHON = """\
import fnmatch, json, os, stat, struct, sys, time, zipfile  # imported now, so later file access is the reader's own
SUB, OUTSIDE = {sub!r}, {outside!r}
swapped = []

def swap_at_first_access(event, args):
    if event in ("open", "os.scandir", "os.listdir") and not swapped:
        swapped.append(event)
        os.rmdir(SUB)
        os.symlink(OUTSIDE, SUB)

source = sys.argv[sys.argv.index("-c") + 1]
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
    racing.write_text(RACING_PYTHON.format(sub=str(sub), outside=str(outside)))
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

    assert sub.is_symlink()  # the swap happened during the look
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


def swap_shards(folder):
    (folder / "a.bin").rename(folder / "tmp")
    (folder / "b.bin").rename(folder / "a.bin")
    (folder / "tmp").rename(folder / "b.bin")


def rewrite_keeping_mtime(file):
    kept = os.stat(file)
    file.write_bytes(b"Y" * 64)  # same size
    os.utime(file, ns=(kept.st_atime_ns, kept.st_mtime_ns))  # as rsync -t, cp -p or touch -r leave it


@pytest.mark.parametrize("change", ["swap same-size shards", "rewrite keeping mtime"])
def test_a_model_changed_without_changing_its_size_or_mtime_is_hashed_again(remote, tmp_path, change):
    if change == "swap same-size shards":
        model = tmp_path / "models" / "checkpoint"
        model.mkdir(parents=True)
        (model / "a.bin").write_bytes(b"A" * 100)
        (model / "b.bin").write_bytes(b"B" * 100)
    else:
        model = tmp_path / "models" / "policy.bin"
        model.parent.mkdir()
        model.write_bytes(b"X" * 64)
    machines = registry(tmp_path, scheduler="none")
    record = dict(remote_model(tmp_path / "out"), path=str(model))  # bc_policy runs; `path` is what is hashed
    one = lambda: run_request(request(record, scenarios=["sensor-offset"]), machines=machines)["model"]
    before = one()

    (swap_shards if change == "swap same-size shards" else rewrite_keeping_mtime)(model)
    after = one()
    hash_cache(remote).unlink()  # with nothing cached, the model is hashed from its content
    fresh = one()

    assert after["sha256"] == fresh["sha256"] != before["sha256"]
    assert after["verified"] is False  # a hash was cached for this path, and the model is not the one hashed then


def hash_cache(remote):
    return remote.home / ".cache" / "robot-testbed" / "model-hashes.json"


