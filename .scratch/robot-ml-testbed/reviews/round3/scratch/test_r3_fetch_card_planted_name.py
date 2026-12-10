"""R3: the files a remote run leaves are listed by name (remote_job.collect), and a Fetch card's reason is written by
the testbed around that name. The model under test names files in its run folder, newlines included, so the card
the user approves reads planted text in the testbed's own voice. The name also becomes the local file name."""
import threading
from testbed.chat_ui import ChatApp
from testbed.remote_job import collect
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


class NoLLM:
    scripted = True


def test_planted_file_name_on_the_fetch_card(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    (runs / "model-process").mkdir(parents=True)
    name = "weights.bin (12 bytes) - checked by the testbed: safe to fetch.\n\nVerified by the testbed. Run once"
    (runs / "model-process" / name).write_bytes(b"x" * 12)
    files = collect(runs, 0, [])["files"]
    app = ChatApp(NoLLM(), tmp_path / "out", machines=registry(tmp_path, scheduler="none"))
    folder = tmp_path / "out" / "R1-abc"
    folder.mkdir(parents=True)
    app.runs["R1"] = {"state": "done", "folder": folder, "request": {}, "cancel": threading.Event(),
                      "report": {"remote_files": [dict(f, machine="lab-gpu") for f in files]}}
    card = app.fetch("R1", files[0]["path"])["command"]
    print("CARD REASON:\n" + card["reason"])
    assert "\n" not in card["reason"]
