"""propose_request on a remote model looks at model.path with folders=[path]: the agent can stat (and, for a
folder, walk) any path on the machine, outside the allowed folders, and learns existence/errors from warnings."""
import json, sys
from harness import setup
tmp, remote, trr = setup("b03")
from testbed.agent import ChatSession
from testbed.machines import load_machines
from test_chat_agent import ScriptedLLM

allowed = remote.home / "models"; allowed.mkdir()
secret_dir = remote.home / ".ssh"; secret_dir.mkdir()
(secret_dir / "id_ed25519").write_text("x" * 411)  # fake key file outside the allowed folders
machines = load_machines({"machines": [{"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable,
                                        "scheduler": "none", "folders": [str(allowed)]}]})
session = ChatSession(ScriptedLLM([]), machines=machines)
# the read-only tool refuses it:
print("list_remote_folder:", session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(secret_dir)})[0][:120])
for path in (secret_dir / "id_ed25519", secret_dir / "id_rsa", secret_dir):
    req = trr.request(trr.remote_model(remote.home / "runs", path=path, job_wall_time=None), metadata={"reasons": {"sensor-offset": "r", "stuck-joint": "r"}})
    text, is_error, proposal = session._tool("propose_request", {"request": req})
    print(f"propose_request model.path={path.name}: warnings={json.loads(text)['warnings'] if not is_error else text}")
    if proposal:
        print("   proposal text model_identity:", json.loads(proposal.text)["metadata"]["model_identity"])
