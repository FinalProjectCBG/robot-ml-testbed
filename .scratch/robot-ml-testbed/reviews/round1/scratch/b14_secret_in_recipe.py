"""A secret's value pasted into a launch recipe (the run interview's text field, or propose_request) is not refused
or blanked anywhere (only propose_command refuses values): it reaches the agent verbatim, the model-records file,
the proposal text (approval card) and - if run - job.json on the remote's shared storage."""
import json, copy
from harness import setup
tmp, remote, trr = setup("b14")
from testbed import secrets
from testbed.chat_ui import ChatApp
import test_run_interview as tri
from test_chat_agent import ScriptedLLM
FAKE = "hf_FAKEFAKEFAKE0123456789abcdef"
secrets.set_secret("HF_TOKEN", FAKE)
answers = copy.deepcopy(tri.ANSWERS)
answers["model_recipe"]["value"] = {"setup": [f"export HF_TOKEN={FAKE}"], "start": "python serve.py"}
records = tmp / "records.json"
app = ChatApp(ScriptedLLM(tri.interview(), tri.say("form"),
                          tri.call("propose_request", request=tri.proposed_request(values={"model_recipe": answers["model_recipe"]["value"]})),
                          tri.say("proposal")),
              out_dir=tmp / "runs", machines=trr.registry(tmp, scheduler="slurm"), model_records=records)
form = app.message("Run the testbed on arm-policy.")["form"]
turn = app.use_these(form["id"], answers)
told = app.session.llm.calls[2]["messages"][-1]["content"]
print("secret value in what the agent read:", FAKE in told)
print("secret value in model-records file:", FAKE in records.read_text())
print("proposal accepted:", turn["proposal"] is not None, "| secret value in proposal text shown on the card:",
      turn["proposal"] is not None and FAKE in turn["proposal"]["text"])
