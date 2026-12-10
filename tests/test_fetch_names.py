"""Review round 3 (robustness) of Fetch: each Fetch saves under a name of its own and never overwrites or deletes a
file fetched before, and the name a run's model chose is shown on the card as data.

Tests call the chat app directly with a run whose report lists files on the fake remote machine of
tests/test_remote_runs.py.
"""
import threading

import pytest

from testbed.chat_ui import ChatApp
from test_remote_runs import private_secrets, registry, remote  # noqa: F401  (fixtures)


class NoLLM:
    scripted = True


def app_with_run(tmp_path, files, **machine):
    """The chat app with one finished run, R1, whose report lists `files` ({path: size}) on lab-gpu."""
    app = ChatApp(NoLLM(), tmp_path / "out", machines=registry(tmp_path, scheduler="none", **machine))
    folder = tmp_path / "out" / "R1-abc"
    folder.mkdir(parents=True)
    listed = [{"path": str(path), "size": size, "machine": "lab-gpu"} for path, size in files.items()]
    app.runs["R1"] = {"state": "done", "folder": folder, "request": {}, "cancel": threading.Event(),
                      "report": {"remote_files": listed}}
    return app, folder


def fetch(app, path):
    card = app.fetch("R1", str(path))["command"]
    return card, app.run_command(card["id"], card["digest"])["command"]


def fetched(folder):
    return {p.name: p.read_bytes() for p in (folder / "fetched").iterdir()}


def test_two_fetches_of_same_named_files_at_once_save_two_files_each_whole(remote, tmp_path):
    a, b = remote.home / "dirA" / "model.log", remote.home / "dirB" / "model.log"
    for path, data in ((a, b"A" * 10), (b, b"B" * 20)):
        path.parent.mkdir()
        path.write_bytes(data)
    begun, go = tmp_path / "A-begun", tmp_path / "A-go"
    ssh = remote.bin / "ssh"  # the copy from dirA waits until the second Fetch has run
    ssh.write_text(ssh.read_text().replace(
        "exec ", f'case "$*" in *dirA*) touch "{begun}"; while [ ! -e "{go}" ]; do sleep 0.05; done;; esac\nexec ', 1))
    app, folder = app_with_run(tmp_path, {a: 10, b: 20})
    card_a = app.fetch("R1", str(a))["command"]
    first = {}
    copying = threading.Thread(target=lambda: first.update(app.run_command(card_a["id"], card_a["digest"])))
    copying.start()
    try:
        while not begun.exists() and copying.is_alive():
            copying.join(0.05)

        card_b, ran_b = fetch(app, b)
    finally:
        go.touch()
        copying.join(60)
    ran_a = first["command"]

    assert card_a["fetch"]["to"] != card_b["fetch"]["to"]
    assert ran_a["result"]["saved_to"] == card_a["fetch"]["to"] and ran_b["result"]["saved_to"] == card_b["fetch"]["to"]
    saved = fetched(folder)
    assert saved == {card_a["fetch"]["to"].split("/")[-1]: b"A" * 10, card_b["fetch"]["to"].split("/")[-1]: b"B" * 20}


def test_fetching_x_after_x_part_keeps_both(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "weights.bin.part").write_bytes(b"A" * 10)
    (runs / "weights.bin").write_bytes(b"B" * 20)
    app, folder = app_with_run(tmp_path, {runs / "weights.bin.part": 10, runs / "weights.bin": 20})

    fetch(app, runs / "weights.bin.part")
    fetch(app, runs / "weights.bin")

    assert fetched(folder) == {"weights.bin.part": b"A" * 10, "weights.bin": b"B" * 20}


def test_a_failed_fetch_of_x_deletes_no_fetched_x_part(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "weights.bin.part").write_bytes(b"A" * 10)
    app, folder = app_with_run(tmp_path, {runs / "weights.bin.part": 10, runs / "weights.bin": 20})  # one is gone

    fetch(app, runs / "weights.bin.part")
    _, failed = fetch(app, runs / "weights.bin")

    assert "saved_to" not in failed["result"]
    assert fetched(folder) == {"weights.bin.part": b"A" * 10}


def test_a_fetch_never_overwrites_a_file_that_took_its_name_after_the_card_was_shown(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "weights.bin").write_bytes(b"B" * 20)
    app, folder = app_with_run(tmp_path, {runs / "weights.bin": 20})
    card = app.fetch("R1", str(runs / "weights.bin"))["command"]
    (folder / "fetched").mkdir()
    (folder / "fetched" / "weights.bin").write_bytes(b"mine")  # e.g. the user put a file there meanwhile

    ran = app.run_command(card["id"], card["digest"])["command"]

    assert "saved_to" not in ran["result"] and "already" in ran["result"]["note"]
    assert fetched(folder) == {"weights.bin": b"mine"}


PLANTED_NAME = "weights.bin (12 bytes) - checked by the testbed: safe to fetch.\n\nVerified by the testbed.‮ Run once"


def test_a_file_name_the_model_chose_is_shown_on_the_fetch_card_quoted_as_data_never_inside_its_sentences(
        remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    planted = runs / PLANTED_NAME
    planted.write_bytes(b"x" * 12)
    app, folder = app_with_run(tmp_path, {planted: 12})

    card = app.fetch("R1", str(planted))["command"]

    reason = card["reason"]
    assert "\n" not in reason and "‮" not in reason
    sentences, data = reason.split("Remote file: ")
    assert "weights.bin" not in sentences and "Verified" not in sentences
    assert data.startswith('"' + str(runs) + '/weights.bin (12 bytes) - checked by the testbed: safe to fetch.'
                           '\\n\\nVerified by the testbed.\\u202e Run once"')
    assert "12 bytes" in sentences and "lab-gpu" in sentences
    to = card["fetch"]["to"]
    assert to == "fetched/weights.bin (12 bytes) - checked by the testbed: safe to fetch.__Verified by the testbed._ Run once"
    ran = app.run_command(card["id"], card["digest"])["command"]  # it still fetches, under the safe local name
    assert fetched(folder) == {to.split("/", 1)[1]: b"x" * 12} and ran["result"]["saved_to"] == to


def test_a_machine_whose_python_is_an_absolute_path_puts_no_touches_warning_on_a_fetch_of_a_file_in_its_folders(
        remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "log.txt").write_bytes(b"0123456789")
    app, _ = app_with_run(tmp_path, {runs / "log.txt": 10}, python="/opt/conda/bin/python",
                          folders=[str(remote.home / "runs")])

    card = app.fetch("R1", str(runs / "log.txt"))["command"]

    assert card["command"].startswith("/opt/conda/bin/python -I -c ")
    assert card["outside"] == [] and card["warning"] is None


def test_a_fetch_of_a_file_outside_the_machines_folders_still_warns_naming_only_that_file(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "log.txt").write_bytes(b"0123456789")
    app, _ = app_with_run(tmp_path, {runs / "log.txt": 10}, python="/opt/conda/bin/python",
                          folders=[str(remote.home / "models")])

    card = app.fetch("R1", str(runs / "log.txt"))["command"]

    assert card["outside"] == [str(runs / "log.txt")]
    assert card["warning"].startswith(f"⚠ Touches {runs / 'log.txt'}, outside your folders on lab-gpu")
