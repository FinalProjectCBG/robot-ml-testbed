"""If running an approved command raises (here: no ssh on PATH -> FileNotFoundError from Popen), the command stays
'running' forever: no result, the card can neither show an outcome nor be rejected, and the agent never hears."""
import os, sys
from harness import setup
tmp, remote, trr = setup("b16")
from testbed.chat_ui import ChatApp
from test_chat_agent import ScriptedLLM, call, say
app = ChatApp(ScriptedLLM(call("propose_command", machine="lab-gpu", command="nvidia-smi", reason="check"), say("ok")),
              out_dir=tmp / "runs", machines=trr.registry(tmp))
c = app.message("check gpus")["commands"][0]
os.environ["PATH"] = str(tmp / "empty")
try:
    app.run_command(c["id"], c["digest"])
except Exception as e:
    print("run_command raised:", type(e).__name__, e)
print("state now:", app.state()["commands"][0]["state"], "| result:", app.state()["commands"][0]["result"])
try: app.reject_command(c["id"])
except ValueError as e: print("reject:", e)
