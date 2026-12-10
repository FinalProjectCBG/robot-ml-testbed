"""R3 (a new way round-2 R2-08 breaks): the live step-log mirror is blanked as TEXT (_mirror: redact.text), but the
live view reads it as JSON. A secret the model writes JSON-escaped in a form the Redactor does not list (e.g. its
ASCII letters as \\uXXXX) passes the text blanking and is decoded by the live view (_records / json.loads), so the
page gets the value. The report is safe (request.py redacts the decoded steps). Made-up secret value."""
import json
from pathlib import Path
from testbed.chat_ui import _records
from testbed.remote_runs import MachineJob
from testbed.secrets import Redactor

FAKE = "sk-test-remote-0123456789abcdef"


def test_escaped_secret_survives_the_live_mirror(tmp_path):
    job = MachineJob.__new__(MachineJob)
    job.redact = Redactor({"FAKE_API_KEY": FAKE})
    escaped = "".join(f"\\u{ord(c):04x}" for c in FAKE)  # what json.loads reads back as the value itself
    line = '{"phase": "plan", "instruction": "' + escaped + '", "step": 0}\n'
    relative = "runs/00-baseline/trace.jsonl"
    job._mirror(tmp_path, {relative: {"from": 0, "to": len(line), "text": line}}, {})
    records = _records(Path(tmp_path) / relative)
    print("live view reads:", records)
    assert FAKE not in json.dumps(records, ensure_ascii=False)
