"""Review round 1 (security and robustness): what a remote machine sends back is data, never control.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py.
"""
import sys
import textwrap
from pathlib import Path

from testbed import run_request
from test_remote_runs import (  # noqa: F401  (fixtures)
    model_program, private_secrets, registry, remote, remote_model, request, wrapped,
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
