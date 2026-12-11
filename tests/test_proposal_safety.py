"""Review round 1 (security): what a proposal and a run interview may carry and look at.

Tests drive the chat UI's HTTP API with the scripted LLM and the fake remote machine of tests/test_remote_runs.py.
"""
import copy
import json

from testbed import secrets
from test_chat_agent import call, say
from test_chat_ui import http
from test_remote_runs import private_secrets, registry, remote, remote_model, request  # noqa: F401  (fixtures)
from test_run_interview import ANSWERS, interview, proposed_request, shown_form, ui  # noqa: F401

FAKE = "hf_FAKEFAKEFAKE0123456789abcdef"  # made up


def test_a_secret_value_in_a_run_interview_answer_is_refused_and_never_saved_or_given_to_the_agent(ui, tmp_path):
    secrets.set_secret("HF_TOKEN", FAKE)
    records = tmp_path / "config" / "model-records.json"
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   say("unused"), records=records)
    form = shown_form(base)
    answers = copy.deepcopy(ANSWERS)
    answers["model_recipe"]["value"] = {"setup": [f"export HF_TOKEN={FAKE}"], "start": "python serve.py"}

    status, body = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 400 and "HF_TOKEN" in body["error"]
    assert FAKE not in json.dumps(body)
    assert not records.exists() or FAKE not in records.read_text()
    assert FAKE not in json.dumps(app.session.llm.calls)
    assert app.state()["form"]["id"] == form["id"]  # the form is still there to correct


def test_a_proposed_request_that_holds_a_secret_value_is_refused_and_the_value_is_never_shown(ui, tmp_path):
    secrets.set_secret("HF_TOKEN", FAKE)
    request = proposed_request(launch_recipe={"setup": [f"export HF_TOKEN={FAKE}"], "start": "python serve.py"})
    base, app = ui(registry(tmp_path, scheduler="slurm"), call("propose_request", request=request),
                   say("I could not propose that."))

    status, turn = http("POST", base + "/api/message", {"text": "Run it."})

    assert status == 200 and turn["proposal"] is None
    [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert tool["is_error"] and "HF_TOKEN" in tool["result"]
    assert FAKE not in json.dumps(turn) and FAKE not in json.dumps(app.state())
    assert app.session.gate.proposals == {}


def remote_request(path, output_folder):
    return request(remote_model(output_folder, path=path), scenarios=["sensor-offset"],
                   metadata={"reasons": {"sensor-offset": "to check it"}})


def proposals(base, *paths):
    """The proposals (or tool results) the agent's propose_request calls gave, one message each."""
    out = []
    for _ in paths:
        _, turn = http("POST", base + "/api/message", {"text": "Run it."})
        [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
        out.append((turn["proposal"], tool))
    return out


def test_a_proposal_never_looks_at_a_model_outside_the_allowed_folders(ui, remote, tmp_path):
    models, private = remote.home / "models", remote.home / "private"
    models.mkdir()
    private.mkdir()
    (private / "notes.txt").write_text("x" * 411)
    (models / "link.npz").symlink_to(private / "notes.txt")  # inside by name, outside once resolved
    paths = [private / "notes.txt", private / "missing.txt", models / "link.npz"]
    script = []
    for path in paths:
        script += [call("propose_request", request=remote_request(path, models / "runs")), say("Here it is.")]
    base, _ = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)

    shown = proposals(base, *paths)

    for path, (proposal, tool) in zip(paths, shown):
        assert not tool["is_error"], tool["result"]
        identity = json.loads(proposal["text"])["metadata"]["model_identity"]
        assert identity == {"machine": "lab-gpu", "path": str(path), "error": "not checked: outside your folders"}
        assert any("not checked: outside your folders" in warning for warning in proposal["warnings"])
        assert "411" not in proposal["text"] and "No such file" not in json.dumps(proposal)
    # Whether it exists is not told: the two outside files' proposals differ only in the path.
    first, second = (json.dumps(p["warnings"]).replace(str(path), "PATH") for path, (p, _) in zip(paths, shown[:2]))
    assert first == second


def test_a_model_in_an_allowed_folder_registered_by_a_symlinked_name_counts_as_inside_it(ui, remote, tmp_path):
    data = remote.home / "data"
    data.mkdir()
    (data / "policy.npz").write_bytes(b"weights")
    models = remote.home / "models"
    models.symlink_to(data)  # the allowed folder, registered by the name of a symlink to it
    base, _ = ui(registry(tmp_path, scheduler="none", folders=[str(models)]),
                 call("propose_request", request=remote_request(models / "policy.npz", models / "runs")),
                 say("Here it is."))

    [(proposal, tool)] = proposals(base, models / "policy.npz")

    assert not tool["is_error"], tool["result"]
    assert "outside your folders" not in json.dumps(proposal)
    assert json.loads(proposal["text"])["metadata"].get("joins_read_folders", []) == []  # both are in it already


def test_a_proposal_lists_the_folders_approving_adds_to_the_read_only_tools_and_refuses_home_root_and_ssh(
        ui, remote, tmp_path):
    models = remote.home / "models"
    models.mkdir()
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "config").write_text("Host x\n")
    wide = [remote.home, remote.home / ".ssh", remote.home.parent, remote.home / ".ssh" / "keys"]  # output folders
    script = []
    for folder in wide:
        script += [call("propose_request", request=remote_request(models / "policy.npz", str(folder))), say("No.")]
    wide += ["/", remote.home]  # model locations
    for path in wide[-2:]:
        script += [call("propose_request", request=remote_request(path, models / "runs")), say("No.")]
    script += [call("propose_request", request=remote_request(models / "policy.npz", remote.home / "scratch")),
               say("Here it is.")]
    base, app = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)

    refused = proposals(base, *wide)
    [(proposal, tool)] = proposals(base, "scratch")

    for folder, (shown, tool_result) in zip(wide, refused):
        assert shown is None and tool_result["is_error"], folder
        assert "home folder" in tool_result["result"] and str(folder) in tool_result["result"]
    assert not tool["is_error"], tool["result"]
    added = json.loads(proposal["text"])["metadata"]["joins_read_folders"]  # models/policy.npz is in one already
    assert added == [str(remote.home / "scratch")]
    assert any(str(remote.home / "scratch") in w and "read-only tools" in w for w in proposal["warnings"])
    listing = app.session._tool("list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / ".ssh")})
    assert listing[1] is True and "outside the allowed folders" in listing[0]


def tool_result(turn, name):
    [tool] = [tool for tool in turn["tools"] if tool["name"] == name]
    return tool


def test_a_folder_that_is_a_symlink_inside_an_allowed_folder_is_judged_by_where_it_leads(ui, remote, tmp_path):
    models, private = remote.home / "models", remote.home / "private"
    models.mkdir()
    private.mkdir()
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "id_ed25519").write_text("FAKE KEY FILE\n")
    (models / "scratch").symlink_to(remote.home)  # e.g. made by anyone who can write the shared models folder
    (models / "elsewhere").symlink_to(private)
    script = [call("propose_request", request=remote_request(models / "policy.npz", models / "scratch")), say("No."),
              call("propose_request", request=remote_request(models / "elsewhere" / "policy.npz", models / "runs")),
              say("Here it is.")]
    base, _ = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)

    _, refused = http("POST", base + "/api/message", {"text": "Run it."})
    _, listed = http("POST", base + "/api/message", {"text": "Run it."})

    tool = tool_result(refused, "propose_request")
    assert refused["proposal"] is None and tool["is_error"], tool["result"]
    assert "home folder" in tool["result"] and str(models / "scratch") in tool["result"]
    proposal = listed["proposal"]
    assert json.loads(proposal["text"])["metadata"]["joins_read_folders"] == [str(models / "elsewhere" / "policy.npz")]
    assert any(str(models / "elsewhere") in w and "read-only tools" in w for w in proposal["warnings"])


def test_a_kept_read_folder_that_now_leads_to_the_home_folder_opens_nothing(ui, remote, tmp_path):
    models = remote.home / "models"
    models.mkdir()
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "id_ed25519").write_text("FAKE KEY FILE\n")
    records = tmp_path / "config" / "model-records.json"
    records.parent.mkdir()
    records.write_text(json.dumps({"model_records": {"arm-policy": {
        "read_folders": {"lab-gpu": [str(models / "scratch")]}}}}))  # approved when it was a folder of its own
    (models / "scratch").symlink_to(remote.home)  # swapped for a symlink since
    script = [call("list_remote_folder", machine="lab-gpu", path=str(models / "scratch" / ".ssh")), say("No."),
              call("list_remote_folder", machine="lab-gpu", path=str(models / "scratch")), say("No.")]
    base, _ = ui(registry(tmp_path, scheduler="none"), *script, records=records)

    _, keys = http("POST", base + "/api/message", {"text": "List it."})
    _, home = http("POST", base + "/api/message", {"text": "List it."})

    for turn in (keys, home):
        tool = tool_result(turn, "list_remote_folder")
        assert tool["is_error"] and "outside the allowed folders" in tool["result"], tool["result"]
        assert "id_ed25519" not in json.dumps(turn) and ".ssh\"" not in tool["result"]


def test_a_folder_whose_name_only_starts_like_an_allowed_folder_is_listed_as_joining(ui, remote, tmp_path):
    models = remote.home / "models"
    models.mkdir()
    (remote.home / "models2").symlink_to(models)  # a sibling by name (where it leads may change any time)
    script = [call("propose_request", request=remote_request(models / "policy.npz", remote.home / "models2")),
              say("Here it is.")]
    base, _ = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)

    _, turn = http("POST", base + "/api/message", {"text": "Run it."})

    assert turn["proposal"] is not None, tool_result(turn, "propose_request")["result"]
    added = json.loads(turn["proposal"]["text"])["metadata"]["joins_read_folders"]
    assert added == [str(remote.home / "models2")]


def test_a_secret_in_the_error_of_the_folder_check_is_blanked_in_the_refusal(ui, remote, tmp_path):
    secrets.set_secret("HF_TOKEN", FAKE)
    broken = tmp_path / "broken-python"
    broken.write_text(f"#!/bin/sh\necho 'cannot start: token {FAKE} expired' >&2\nexit 1\n")
    broken.chmod(0o755)
    script = [call("propose_request", request=remote_request("/data/models/policy.npz", "/data/runs")),
              say("I could not propose that.")]
    base, app = ui(registry(tmp_path, scheduler="none", python=str(broken)), *script)

    _, turn = http("POST", base + "/api/message", {"text": "Run it."})

    tool = tool_result(turn, "propose_request")
    assert tool["is_error"] and "could not check" in tool["result"], tool["result"]
    assert "[secret HF_TOKEN]" in tool["result"]
    assert FAKE not in json.dumps(turn) and FAKE not in json.dumps(app.session.llm.calls)


def test_a_model_not_hashed_yet_is_said_to_be_identified_by_every_part_of_its_fingerprint(ui, remote, tmp_path):
    models = remote.home / "models"
    models.mkdir()
    (models / "policy.npz").write_bytes(b"x" * 64)
    script = [call("propose_request", request=remote_request(models / "policy.npz", models / "runs")), say("Here.")]
    base, _ = ui(registry(tmp_path, scheduler="none", folders=[str(models)]), *script)

    _, turn = http("POST", base + "/api/message", {"text": "Run it."})

    [warning] = [w for w in turn["proposal"]["warnings"] if "not been hashed yet" in w]
    assert "(path, size, modification time, inode and status-change time)" in warning
