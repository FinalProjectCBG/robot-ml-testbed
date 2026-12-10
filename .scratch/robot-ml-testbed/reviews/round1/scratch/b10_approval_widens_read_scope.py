"""Approving a run adds the proposal's model.path and output_folder to the machine's allowed folders for the rest of
the session. An output_folder the agent chose (e.g. a parent like the home folder) silently widens what the
read-only tools may list/inspect, with nothing on the proposal saying so."""
import json, sys, time
from harness import setup
tmp, remote, trr = setup("b10")
from testbed.chat_ui import ChatApp
from test_chat_agent import ScriptedLLM, call, say
(remote.home / "models").mkdir(); (remote.home / ".ssh").mkdir(); (remote.home / ".ssh" / "config").write_text("Host x\n")
machines = trr.registry(tmp, scheduler="none", folders=[str(remote.home / "models")])
req = trr.request(trr.remote_model(str(remote.home)), scenarios=["sensor-offset"],
                  metadata={"reasons": {"sensor-offset": "r"}})
app = ChatApp(ScriptedLLM(call("propose_request", request=req), say("ok")), out_dir=tmp / "runs", machines=machines)
turn = app.message("run it")
print("before approval, list ~/.ssh:", app.session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / ".ssh")})[0][:60])
p = turn["proposal"]; app.approve(p["id"], p["digest"])
print("allowed folders now:", machines["lab-gpu"].allowed_folders())
print("after approval, list ~/.ssh:", app.session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / ".ssh")})[0][-200:])
time.sleep(3)
