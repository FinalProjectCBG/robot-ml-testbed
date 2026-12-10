"""R3: ChatApp.fetch picks the local name by checking only whether fetched/<name> exists. While a first Fetch is
still copying (it writes fetched/<name>.part; a Fetch may take up to an hour), a Fetch of another remote file with
the same name gets the same local name. Both write the same .part file at once; one result then names a file that
holds the other's bytes (or a mix), and the other fails with no file. Here: two runs' 'model.log'
(dirA's is 10 'A's, dirB's 20 'B's); the ssh to the machine is slow for the dirA copy."""
import threading, time
from testbed.chat_ui import ChatApp
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


class NoLLM:
    scripted = True


def test_two_fetches_of_same_named_files(remote, tmp_path):
    slow = remote.bin / "ssh"
    real = slow.read_text()
    slow.write_text(real.replace("exec ", 'case "$*" in *dirA*) sleep 2;; esac\nexec ', 1))
    a, b = remote.home / "dirA" / "model.log", remote.home / "dirB" / "model.log"
    for path, data in ((a, b"A" * 10), (b, b"B" * 20)):
        path.parent.mkdir()
        path.write_bytes(data)
    app = ChatApp(NoLLM(), tmp_path / "out", machines=registry(tmp_path, scheduler="none"))
    folder = tmp_path / "out" / "R1-abc"
    folder.mkdir(parents=True)
    files = [{"path": str(a), "size": 10, "machine": "lab-gpu"}, {"path": str(b), "size": 20, "machine": "lab-gpu"}]
    app.runs["R1"] = {"state": "done", "folder": folder, "request": {}, "cancel": threading.Event(),
                      "report": {"remote_files": files}}
    results = {}
    card_a = app.fetch("R1", str(a))["command"]
    first = threading.Thread(target=lambda: results.setdefault("A", app.run_command(card_a["id"], card_a["digest"])))
    first.start()
    time.sleep(0.5)  # the first Fetch is copying
    card_b = app.fetch("R1", str(b))["command"]
    print("A saves as:", card_a["fetch"]["to"], "| B saves as:", card_b["fetch"]["to"])
    results["B"] = app.run_command(card_b["id"], card_b["digest"])
    first.join()
    for key in "AB":
        print(key, results[key]["command"]["state"], results[key]["command"]["result"])
    print("files here:", {p.name: p.read_bytes() for p in (folder / "fetched").iterdir()})
    assert card_a["fetch"]["to"] != card_b["fetch"]["to"]
