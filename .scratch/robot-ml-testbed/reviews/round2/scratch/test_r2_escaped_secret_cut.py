"""R2-05: the round-1 fix for B01 trims (longest value - 1) characters after a byte cut, but the Redactor also
blanks a value's JSON-escaped form, which can be much longer (a non-ASCII value written by Python's json.dump,
ensure_ascii=True by default: 6 characters per accented letter). When that form is split by the cut, most of it
stays in the output the agent and the page see. Runs through the real MachineJob/ssh path (fake ssh)."""
import json
from testbed import secrets
from testbed import commands
from test_remote_runs import private_secrets, registry, remote  # noqa: F401

VALUE = "ÄÖÜßäöüé-pw"  # made up; 11 characters
ESCAPED = json.dumps(VALUE)[1:-1]  # ÄÖ... as a Python-written JSON file holds it


def test_escaped_form_cut(remote, tmp_path):
    secrets.set_secret("FAKE_DB_PASSWORD", VALUE)
    machines = registry(tmp_path, scheduler="none", folders=[str(remote.home)])
    label = "[secret FAKE_DB_PASSWORD]"
    for shift in (40,):
        # Many copies first (each 51 bytes blanked to a 25-character label), then filler, then a copy the cut splits.
        copies = 300
        cut_at = commands.MAX_OUTPUT + 2 * len(VALUE.encode())  # the byte cut run() asks for
        filler = cut_at - copies * len(ESCAPED) - shift
        if filler < 0:
            continue
        content = ESCAPED * copies + "x" * filler + ESCAPED + "\n"
        (remote.home / "config.json").write_text(content)
        approvals = commands.CommandApprovals(machines)
        p = approvals.propose("lab-gpu", f"cat {remote.home}/config.json", "look")
        approvals.take(p.id, p.digest)
        result = commands.run(p, machines["lab-gpu"])
        tail = result["output"].rstrip("x")[-40:] if not result["output"].endswith(label) else ""
        if "\\u00c4\\u00d6" in result["output"][-60:]:
            print("shift", shift, "truncated", result["truncated"], "last 50 chars shown:", repr(result["output"][-50:]))
            assert False, "most of the escaped secret is shown"
