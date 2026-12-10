"""R2-02: a model location / output folder that is a symlink INSIDE an allowed folder is not listed in
joins_read_folders and is never checked by too_wide; approving it opens the folder it points to (here the
remote home, with ~/.ssh) to the read-only tools. Round 1 fix B10 bypassed."""
import json, time
from test_chat_agent import call, say
from test_chat_ui import http
from test_remote_runs import private_secrets, registry, remote, remote_model, request  # noqa: F401
from test_run_interview import ui  # noqa: F401
from test_proposal_safety import remote_request


def test_symlink_in_allowed_folder(ui, remote, tmp_path):
    models = remote.home / "models"
    models.mkdir()
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "id_ed25519").write_text("FAKE KEY FILE\n")
    (models / "scratch").symlink_to(remote.home)  # e.g. made by anyone who can write the shared models folder
    script = [call("propose_request", request=remote_request(models / "policy.npz", models / "scratch")),
              say("Here it is.")]
    base, app = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)
    before = app.session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / ".ssh")})
    _, turn = http("POST", base + "/api/message", {"text": "Run it."})
    proposal = turn["proposal"]
    print("BEFORE approval:", before[0][:120])
    print("joins_read_folders:", json.loads(proposal["text"])["metadata"].get("joins_read_folders"))
    print("warnings:", proposal["warnings"])
    status, body = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    print("approve:", status, body)
    after = app.session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(models / "scratch" / ".ssh")})
    print("AFTER approval, list models/scratch/.ssh:", after[0][:400])
    for _ in range(100):
        if app.runs and app.run_status("R1")["state"] != "running":
            break
        time.sleep(0.2)
    assert "outside" in before[0] and after[1] is True, "fixed? BUG: the remote home's ~/.ssh became readable without being listed on the proposal"
