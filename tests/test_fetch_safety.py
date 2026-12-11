"""Review round 2 (security and robustness) of Fetch: copying a file a remote run left to this computer, through a
command approval (ticket 44, ADR 0005).

Tests drive the chat UI's HTTP API with the scripted LLM and the fake remote machine of tests/test_remote_runs.py.
"""
import json
import os
import sys
from pathlib import Path

from testbed import secrets
from test_chat_ui import http
from test_command_approval import ran as sent
from test_remote_runs import model_program, private_secrets, registry, remote, remote_model, request, wrapped  # noqa: F401
from test_remote_runs_review3 import _gone_within
from test_remote_runs_ui import approve, done, proposed, ui, wait  # noqa: F401

FAKE = "sk-test-fetch-0123456789abcdef"  # made up


def run_leaving(ui, remote, tmp_path, content=b"0123456789"):
    """A remote run whose model leaves log.txt (`content`) in its output folder. Returns (base, app, run id, the
    listed file)."""
    program = model_program(tmp_path, f"""\
        with open("log.txt", "wb") as handle:
            handle.write({content!r})

        def act(observation):
            return [0.0, 0.0]
    """)
    model = remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))
    base, app = ui(registry(tmp_path, scheduler="none"), *proposed(request(model, scenarios=["sensor-offset"])))
    run_id, _ = approve(base)
    report = wait(base, run_id, done)["report"]
    listed = next(f for f in report["remote_files"] if f["path"].endswith("/log.txt"))
    return base, app, run_id, listed


def fetch(base, run_id, path):
    _, answer = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": path})
    card = answer["command"]
    status, ran = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})
    return status, ran["command"]


def fetched(app, run_id):
    folder = Path(app.runs[run_id]["folder"]) / "fetched"
    return {p.name: p.read_bytes() for p in folder.iterdir()} if folder.exists() else {}


def test_a_listed_file_swapped_for_a_symlink_after_the_listing_is_not_fetched(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "id_ed25519").write_bytes(b"FAKE KEY")  # shorter than the listed size
    Path(listed["path"]).unlink()
    Path(listed["path"]).symlink_to(remote.home / ".ssh" / "id_ed25519")

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and card["state"] == "ran" and "saved_to" not in card["result"], card["result"]
    assert fetched(app, run_id) == {}


def test_a_fetch_saves_no_more_than_the_size_the_card_shows(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    assert listed["size"] == 10
    Path(listed["path"]).write_bytes(b"x" * (5 << 20))  # grew since the listing

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and "saved_to" not in card["result"], card["result"]
    assert "10 bytes" in card["result"]["note"]
    assert all(len(saved) <= 10 for saved in fetched(app, run_id).values())
    assert not list((Path(app.runs[run_id]["folder"]) / "fetched").glob("*.part"))


def test_a_machine_that_sends_more_than_the_listed_size_fills_nothing_here(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    flood = remote.bin / "flooding_ssh.py"  # whatever was asked, the machine sends 1 MiB (it could send forever)
    flood.write_text("import sys\nsys.stdout.buffer.write(b'x' * (1 << 20))\n")
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{flood}" "$@"\n')

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and "saved_to" not in card["result"] and "more than the 10 bytes" in card["result"]["note"]
    assert fetched(app, run_id) == {}


def test_a_second_fetch_of_the_same_file_keeps_the_first(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    fetch(base, run_id, listed["path"])
    Path(listed["path"]).write_bytes(b"abcdefghij")  # same size, other bytes

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and card["result"]["saved_to"] == "fetched/2-log.txt"
    assert fetched(app, run_id) == {"log.txt": b"0123456789", "2-log.txt": b"abcdefghij"}


def test_a_fetch_that_cannot_be_run_is_marked_failed(ui, remote, tmp_path, monkeypatch):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no ssh here

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and card["state"] == "failed" and "could not be run" in card["result"]["note"]
    _, state = http("GET", base + "/api/state")
    assert state["commands"][-1]["state"] == "failed"


def test_a_secret_in_a_failed_fetchs_error_is_blanked(ui, remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    failing = remote.bin / "failing_ssh.py"  # the machine answers the Fetch with an error naming the secret
    failing.write_text(f"import sys\nsys.stderr.write('token {FAKE} refused\\n')\nsys.exit(1)\n")
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{failing}" "$@"\n')

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and "token [secret FAKE_API_KEY] refused" in card["result"]["note"]
    _, state = http("GET", base + "/api/state")
    assert FAKE not in json.dumps(card) and FAKE not in json.dumps(state)


# --- review round 3: what a Fetch runs there, and what stops it ---------------------------------------------------

def test_a_fetch_runs_there_exactly_the_line_its_card_shows_inside_the_time_limit_of_a_fetch(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    _, answer = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": listed["path"]})
    card = answer["command"]

    status, ran = http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})

    limit = 3602  # a Fetch's time limit of an hour (a large file is slow to copy), and the 2 s the remote limit waits
    assert f"exec timeout -s KILL {limit} sh -c " in card["line"]
    assert f" {limit} sh -c " in card["line"].split("; elif ")[1]  # with the machine's Python where no `timeout`
    assert status == 200 and ran["command"]["result"]["saved_to"] == "fetched/log.txt", ran["command"]["result"]
    assert sent(remote)[-1] == card["line"]  # the line on the card, not one of its own
    assert fetched(app, run_id) == {"log.txt": b"0123456789"}


def test_a_listed_file_swapped_for_a_named_pipe_is_not_fetched(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    Path(listed["path"]).unlink()
    os.mkfifo(listed["path"])  # what it gives is whatever another process writes into it

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and "saved_to" not in card["result"], card["result"]
    assert "not a regular file" in card["result"]["note"]
    assert fetched(app, run_id) == {}


def test_a_file_grown_by_one_byte_since_the_listing_is_refused_on_the_machine_saying_its_size_now(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    Path(listed["path"]).write_bytes(b"x" * 11)  # 10 bytes when listed

    status, card = fetch(base, run_id, listed["path"])

    assert status == 200 and "saved_to" not in card["result"], card["result"]
    assert "11 bytes now" in card["result"]["note"]  # the machine refused to send it: only it knows the size now
    assert fetched(app, run_id) == {}


def test_a_machine_that_keeps_sending_past_the_listed_size_is_stopped_at_once(ui, remote, tmp_path):
    base, app, run_id, listed = run_leaving(ui, remote, tmp_path)
    pid = tmp_path / "flood.pid"
    flood = remote.bin / "endless_ssh.py"  # whatever was asked, the machine sends and sends
    flood.write_text(f"import os, sys\nopen({str(pid)!r}, 'w').write(str(os.getpid()))\n"
                     "while True:\n    sys.stdout.buffer.write(b'x' * (1 << 16))\n")
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{flood}" "$@"\n')

    status, card = fetch(base, run_id, listed["path"])  # answered well within the Fetch's time limit of an hour

    assert status == 200 and "saved_to" not in card["result"] and "more than the 10 bytes" in card["result"]["note"]
    assert _gone_within(int(pid.read_text()), 5)
    assert fetched(app, run_id) == {}
