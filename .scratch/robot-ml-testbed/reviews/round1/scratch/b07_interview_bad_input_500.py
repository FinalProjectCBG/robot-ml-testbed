"""Run interview robustness: a model-records file that is valid JSON of the wrong shape, or an answer that is not an
object, raise AttributeError/TypeError (not ValueError): the agent turn / the Use these POST fails with a 500-style
error instead of a clear 400, and a bad records file blocks every run interview."""
import json, threading
from harness import setup
tmp, remote, trr = setup("b07")
from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, say
from test_chat_ui import http

def start(records, *script):
    app = ChatApp(ScriptedLLM(*script), out_dir=tmp / "runs", machines=trr.registry(tmp, scheduler="none"),
                  model_records=records)
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"

iv = call("show_run_interview", model="arm-policy", model_type="control-policy", test_level="simulation")
cases = {"records is a list": [], "record is a string": {"model_records": {"arm-policy": "oops"}},
         "answers is a list": {"model_records": {"arm-policy": {"answers": ["x"]}}}}
for label, content in cases.items():
    rec = tmp / f"{label}.json"; rec.write_text(json.dumps(content))
    base = start(rec, iv, say("form"))
    print(f"[{label}] POST /api/message ->", http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy"}))

rec = tmp / "ok.json"
for label, answers in {"answer not an object": {"machine": "lab-gpu"},
                       "unhashable machine value": {"machine": {"value": ["lab-gpu"]}}}.items():
    base = start(rec, iv, say("form"))
    status, turn = http("POST", base + "/api/message", {"text": "Run the testbed on arm-policy"})
    print(f"[{label}] POST /api/interview ->", http("POST", base + "/api/interview", {"form": turn["form"]["id"], "answers": answers}))
