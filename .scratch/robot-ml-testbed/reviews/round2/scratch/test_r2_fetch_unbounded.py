"""R2-04: Fetch saves however many bytes the remote `cat` sends. The card says '(10 bytes)', but nothing holds it
to that: a file that grew, or was swapped for a symlink to something large (or endless, e.g. /dev/zero), after the
report listed it is written to this computer for up to FETCH_TIMEOUT (1 h)."""
import threading
from pathlib import Path
from testbed.chat_ui import ChatApp
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


class NoLLM:
    scripted = True


def test_fetch_is_not_held_to_the_listed_size(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    small = runs / "model-process" / "01-baseline.stderr.log"
    small.parent.mkdir()
    small.write_text("0123456789")  # 10 bytes when the run's report listed it
    app = ChatApp(NoLLM(), tmp_path / "out", machines=registry(tmp_path, scheduler="none"))
    folder = tmp_path / "out" / "R1-abc"
    folder.mkdir(parents=True)
    app.runs["R1"] = {"state": "done", "folder": folder, "request": {}, "cancel": threading.Event(),
                      "report": {"remote_files": [{"path": str(small), "size": 10, "machine": "lab-gpu"}]}}
    card = app.fetch("R1", str(small))["command"]
    print("card reason:", card["reason"])
    small.unlink()
    big = remote.home / "big.bin"
    big.write_bytes(b"\0" * (50 << 20))
    small.symlink_to(big)  # swapped after the listing
    done = app.run_command(card["id"], card["digest"])["command"]
    saved = folder / done["result"]["saved_to"]
    print("result:", done["result"], "| bytes on this computer:", saved.stat().st_size)
    assert saved.stat().st_size <= 10
