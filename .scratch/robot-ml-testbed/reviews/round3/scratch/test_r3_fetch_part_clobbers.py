"""R3: a Fetch writes to '<to>.part' and renames it to <to> (or deletes it on failure). The name check in
ChatApp.fetch keeps <to> new, but not '<to>.part': fetching a remote 'x' after a remote 'x.part' was fetched
overwrites the fetched x.part and then renames it away (or, if the second Fetch fails, deletes it)."""
import threading
from testbed.chat_ui import ChatApp
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


class NoLLM:
    scripted = True


def test_second_fetch_clobbers_the_first(remote, tmp_path):
    runs = remote.home / "runs" / "R"
    runs.mkdir(parents=True)
    (runs / "weights.bin.part").write_bytes(b"A" * 10)
    (runs / "weights.bin").write_bytes(b"B" * 20)
    app = ChatApp(NoLLM(), tmp_path / "out", machines=registry(tmp_path, scheduler="none"))
    folder = tmp_path / "out" / "R1-abc"
    folder.mkdir(parents=True)
    files = [{"path": str(runs / "weights.bin.part"), "size": 10, "machine": "lab-gpu"},
             {"path": str(runs / "weights.bin"), "size": 20, "machine": "lab-gpu"}]
    app.runs["R1"] = {"state": "done", "folder": folder, "request": {}, "cancel": threading.Event(),
                      "report": {"remote_files": files}}
    for entry in files:
        card = app.fetch("R1", entry["path"])["command"]
        print(app.run_command(card["id"], card["digest"])["command"]["result"])
    kept = sorted(p.name for p in (folder / "fetched").iterdir())
    print("fetched files here:", kept)
    assert kept == ["weights.bin", "weights.bin.part"]
