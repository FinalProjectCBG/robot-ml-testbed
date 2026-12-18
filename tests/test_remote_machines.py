"""Ticket 42: remote machines registered by their ~/.ssh/config host alias, surveyed and looked into read-only.

Tests drive the chat UI's HTTP API with the scripted LLM of the ticket 36 tests. The remote
machine is a fake `ssh` first on PATH (as in the ticket 25 tests): it runs the remote command
here, with HOME set to a folder standing in for the remote home and PATH set to a folder of
fake remote tools, and it logs what it was given. FAKE_SSH_MODES sets, per host alias, how the
fake answers: "ok", "login" (ssh cannot authenticate without prompting) or "refuse".
"""
import base64
import json
import os
import shutil
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from testbed import secrets
from testbed.chat_ui import ChatApp, make_server
from testbed.machines import load_machines
from test_chat_agent import ScriptedLLM, call, say  # noqa: F401
from test_chat_ui import http

ROOT = Path(__file__).resolve().parent.parent
FAKE_SSH = textwrap.dedent(
    """\
    import json, os, subprocess, sys
    args, host, identity = sys.argv[1:], None, None
    while args:
        arg = args.pop(0)
        if arg == "--":
            host = args.pop(0)
            break
        if arg in ("-p", "-i", "-o", "-l", "-F"):
            value = args.pop(0)
            if arg == "-i":
                identity = {"text": open(value).read(), "mode": oct(os.stat(value).st_mode & 0o777), "path": value}
            continue
        if not arg.startswith("-"):
            host = arg
            break
    with open(os.environ["FAKE_SSH_LOG"], "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "host": host, "identity": identity}) + "\\n")
    mode = json.loads(os.environ.get("FAKE_SSH_MODES") or "{}").get(host, "ok")
    if mode == "login":
        sys.stderr.write(host + ": Permission denied (publickey,keyboard-interactive).\\n")
        sys.exit(255)
    if mode == "refuse":
        sys.stderr.write("ssh: connect to host " + host + " port 22: Connection refused\\n")
        sys.exit(255)
    env = {"HOME": os.environ["FAKE_SSH_HOME"], "PATH": os.environ["FAKE_REMOTE_PATH"]}
    sys.exit(subprocess.run(["sh", "-c", " ".join(args)], env=env).returncode)
    """
)


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A fake remote machine. Returns an object with its home, its tool folder, set_mode and calls."""
    bin_dir, home, tools, log = tmp_path / "bin", tmp_path / "remote-home", tmp_path / "remote-bin", tmp_path / "ssh.jsonl"
    for folder in (bin_dir, home, tools):
        folder.mkdir()
    (bin_dir / "fake_ssh.py").write_text(FAKE_SSH)
    ssh = bin_dir / "ssh"
    ssh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir / "fake_ssh.py"}" "$@"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SSH_HOME", str(home))
    monkeypatch.setenv("FAKE_SSH_LOG", str(log))
    # Only expose the utilities used here. Tests add container tools and timeout explicitly.
    utilities = tmp_path / "remote-utils"
    utilities.mkdir()
    for name in ("sh", "cat", "head", "sleep", "touch", "yes"):
        (utilities / name).symlink_to(shutil.which(name, path="/usr/bin:/bin"))
    monkeypatch.setenv("FAKE_REMOTE_PATH", f"{tools}{os.pathsep}{utilities}")

    class Remote:
        pass

    machine = Remote()
    machine.home, machine.tools = home, tools

    def set_mode(host, mode):
        modes = json.loads(os.environ.get("FAKE_SSH_MODES") or "{}")
        modes[host] = mode
        monkeypatch.setenv("FAKE_SSH_MODES", json.dumps(modes))

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def tool(name, script):
        path = tools / name
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o755)

    machine.set_mode, machine.calls, machine.tool = set_mode, calls, tool
    return machine


@pytest.fixture
def ui(tmp_path):
    """Start the UI with registered machines; returns (base URL, the LLM, the app)."""
    servers = []

    def start(machines, *script):
        config = tmp_path / "remote-machines.json"
        config.write_text(json.dumps({"machines": machines}))
        llm = ScriptedLLM(*script)
        app = ChatApp(llm, out_dir=tmp_path / "runs", machines=load_machines(config))
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", llm, app

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def machine(name="lab-gpu", **extra):
    return dict({"name": name, "host": name, "python": sys.executable, "folders": []}, **extra)


def test_a_registered_machine_shows_in_the_machines_panel_with_its_folders_and_as_connected(ui, remote, tmp_path):
    models = tmp_path / "data" / "models"
    models.mkdir(parents=True)
    base, _, _ = ui([machine(folders=[str(models)])])

    status, panel = http("GET", base + "/api/machines")

    assert status == 200
    [entry] = panel["machines"]
    assert entry["name"] == "lab-gpu" and entry["host"] == "lab-gpu"
    assert entry["folders"] == [str(models)]
    assert entry["status"] == "connected"
    assert entry["survey"] is None  # not surveyed yet
    [check] = remote.calls()
    assert "BatchMode=yes" in check["argv"]


def test_each_machine_shows_as_connected_needing_a_login_with_the_ssh_command_or_unreachable(ui, remote):
    remote.set_mode("cluster", "login")
    remote.set_mode("old-box", "refuse")
    base, _, _ = ui([machine("lab-gpu"), machine("cluster"), machine("old-box")])

    _, panel = http("GET", base + "/api/machines")

    status = {entry["name"]: entry for entry in panel["machines"]}
    assert status["lab-gpu"]["status"] == "connected"
    assert status["cluster"]["status"] == "needs login" and status["cluster"]["hint"] == "ssh cluster"
    assert status["old-box"]["status"] == "unreachable" and "Connection refused" in status["old-box"]["detail"]
    for call_made in remote.calls():  # ssh never waits for a password: it fails instead of prompting
        assert "BatchMode=yes" in call_made["argv"]


def gpu_cluster(remote):
    """Give the fake remote machine two GPUs, Slurm and Apptainer."""
    remote.tool("nvidia-smi", 'printf "NVIDIA A100-SXM4-80GB, 81920 MiB\\nNVIDIA A100-SXM4-80GB, 81920 MiB\\n"\n')
    remote.tool("sbatch", "exit 0\n")
    remote.tool("apptainer", "exit 0\n")


def test_survey_again_reports_gpus_scheduler_container_tools_and_python_with_numpy(ui, remote):
    gpu_cluster(remote)
    base, _, _ = ui([machine()])

    status, survey = http("POST", base + "/api/machines/lab-gpu/survey", {})

    assert status == 200
    assert survey["gpus"] == ["NVIDIA A100-SXM4-80GB, 81920 MiB"] * 2
    assert survey["scheduler"] == "slurm"
    assert survey["container_tools"] == ["apptainer"]
    assert survey["python"]["command"] == sys.executable
    assert survey["python"]["numpy"]  # its version
    assert survey["problems"] == []
    _, panel = http("GET", base + "/api/machines")
    assert panel["machines"][0]["survey"] == survey  # the panel shows the last survey


def test_a_plain_server_has_no_scheduler_and_no_gpus(ui, remote):
    base, _, _ = ui([machine()])

    _, survey = http("POST", base + "/api/machines/lab-gpu/survey", {})

    assert survey["gpus"] == [] and survey["scheduler"] == "none" and survey["container_tools"] == []


def test_a_remote_python_without_numpy_is_reported_clearly(ui, remote, tmp_path):
    shadow = tmp_path / "no-numpy"
    (shadow / "numpy").mkdir(parents=True)
    (shadow / "numpy" / "__init__.py").write_text("raise ImportError('No module named numpy')\n")
    remote.tool("python-without-numpy", f'PYTHONPATH="{shadow}" exec "{sys.executable}" "$@"\n')
    base, _, _ = ui([machine(python="python-without-numpy")])

    _, survey = http("POST", base + "/api/machines/lab-gpu/survey", {})

    assert survey["python"]["version"] and survey["python"]["numpy"] is None
    [problem] = survey["problems"]
    assert "python-without-numpy" in problem and "no numpy" in problem


def test_the_machine_entry_can_override_the_scheduler_the_survey_detected(ui, remote):
    gpu_cluster(remote)
    base, _, _ = ui([machine(scheduler="none")])

    _, survey = http("POST", base + "/api/machines/lab-gpu/survey", {})

    assert survey["scheduler"] == "none" and survey["scheduler_detected"] == "slurm"


def test_surveying_a_machine_that_needs_a_login_says_so_and_an_unknown_one_is_not_found(ui, remote):
    remote.set_mode("lab-gpu", "login")
    base, _, _ = ui([machine()])

    status, body = http("POST", base + "/api/machines/lab-gpu/survey", {})
    assert status == 502 and "Permission denied" in body["error"]
    status, _ = http("POST", base + "/api/machines/nowhere/survey", {})
    assert status == 404


def last_tool_results(llm):
    return llm.calls[-1]["messages"][-1]["content"]


@pytest.fixture
def models(tmp_path):
    """A model location on the fake remote machine, with a sibling folder that is not allowed."""
    data = tmp_path / "data"
    (data / "models" / "smolvla").mkdir(parents=True)
    (data / "models" / "smolvla" / "config.json").write_text(json.dumps({"type": "smolvla", "chunk_size": 50}))
    (data / "models" / "policy.npz").write_bytes(b"")
    (data / "private").mkdir()
    (data / "private" / "notes.txt").write_text("someone else's work")
    return data


def test_the_agent_lists_a_model_location_and_sees_the_listing_marked_as_untrusted_remote_data(ui, remote, models):
    base, llm, _ = ui([machine(folders=[str(models / "models")])],
                      call("list_remote_folder", machine="lab-gpu", path=str(models / "models")),
                      say("There is a SmolVLA folder and an npz policy."))

    status, turn = http("POST", base + "/api/message", {"text": "What models are on lab-gpu?"})

    assert status == 200
    [result] = last_tool_results(llm)
    assert result["is_error"] is False
    shown = json.loads(result["content"])
    assert "untrusted" in shown["notice"] and "lab-gpu" in shown["notice"]
    assert shown["data"]["entries"] == [{"name": "policy.npz", "kind": "file", "size": 0},
                                        {"name": "smolvla", "kind": "folder"}]
    [line] = turn["tools"]  # the quiet line in the chat, with what the tool returned
    assert line["name"] == "list_remote_folder" and "lab-gpu" in line["label"]
    assert line["result"] == result["content"] and line["is_error"] is False


def escapes(models):
    """Paths that look inside the model location but lead out of it."""
    (models / "models-other").mkdir()
    (models / "models" / "escape").symlink_to(models / "private")
    (models / "models" / "smolvla" / "notes-link").symlink_to(models / "private" / "notes.txt")
    return [
        str(models / "models" / ".." / "private"),  # '..'
        str(models / "models" / "escape"),  # a symlinked folder
        str(models / "models" / "escape" / "notes.txt"),  # through it
        str(models / "models" / "smolvla" / "notes-link"),  # a symlinked file
        str(models / "models-other"),  # a sibling whose name starts the same
        "/etc",
    ]


def assert_all_refused(turns, paths):
    """Each of these LLM calls was shown a refusal for the path the call before it asked about."""
    assert len(turns) >= len(paths)
    for path, turn in zip(paths, turns):
        [result] = turn["messages"][-1]["content"]
        assert result["is_error"] is True, path
        assert "outside the allowed folders" in result["content"], (path, result["content"])
        assert "someone else's work" not in result["content"] and "notes.txt" not in result["content"].replace(path, "")


def test_listing_refuses_paths_outside_the_allowed_folders_after_resolving_symlinks_and_dots(ui, remote, models):
    paths = escapes(models)
    base, llm, _ = ui([machine(folders=[str(models / "models")])],
                      *[call("list_remote_folder", machine="lab-gpu", path=path) for path in paths], say("Done."))

    http("POST", base + "/api/message", {"text": "Look around."})

    assert len(llm.calls) == len(paths) + 1
    assert_all_refused(llm.calls[1:], paths)


def test_the_agent_finds_files_by_pattern_without_following_symlinks_out_of_the_folder(ui, remote, models):
    paths = escapes(models)
    folder = str(models / "models")
    base, llm, _ = ui([machine(folders=[folder])],
                      call("find_remote_files", machine="lab-gpu", folder=folder, pattern="*.json"),
                      call("find_remote_files", machine="lab-gpu", folder=folder, pattern="*.txt"),
                      *[call("find_remote_files", machine="lab-gpu", folder=path, pattern="*") for path in paths],
                      say("Found the config."))

    _, turn = http("POST", base + "/api/message", {"text": "Find the configs."})

    found = json.loads(llm.calls[1]["messages"][-1]["content"][0]["content"])["data"]
    assert found["matches"] == [str(models / "models" / "smolvla" / "config.json")]
    texts = json.loads(llm.calls[2]["messages"][-1]["content"][0]["content"])["data"]
    assert texts["matches"] == []  # notes.txt lies behind the 'escape' symlink: not followed
    assert_all_refused(llm.calls[3:], paths)
    assert "*.json" in turn["tools"][0]["label"]


class _Touches:
    """Pickled, this would create a file when loaded."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (open, (self.path, "w"))


def test_the_agent_inspects_model_files_without_loading_them(ui, remote, models, tmp_path):
    import pickle
    import shutil
    import struct

    folder = models / "models"
    header = json.dumps({"__metadata__": {"format": "pt"}, "w": {"dtype": "F32", "shape": [2, 3], "data_offsets": [0, 24]},
                         "b": {"dtype": "F32", "shape": [3], "data_offsets": [24, 36]}}).encode()
    (folder / "policy.safetensors").write_bytes(struct.pack("<Q", len(header)) + header + b"\0" * 36)
    shutil.copy(ROOT / "models" / "bc_policy.npz", folder / "policy.npz")
    marker = tmp_path / "loaded-marker"
    (folder / "policy.pt").write_bytes(pickle.dumps(_Touches(str(marker)), protocol=2))
    looks = ["policy.safetensors", "policy.npz", "policy.pt", "smolvla"]
    base, llm, _ = ui([machine(folders=[str(folder)])],
                      *[call("inspect_remote_model", machine="lab-gpu", path=str(folder / name)) for name in looks],
                      say("Four models."))

    _, turn = http("POST", base + "/api/message", {"text": "Describe the models."})

    seen = [json.loads(c["messages"][-1]["content"][0]["content"])["data"] for c in llm.calls[1:]]
    safetensors, npz, pt, smolvla = seen
    assert safetensors["format"] == "safetensors" and safetensors["size"] == 8 + len(header) + 36
    assert safetensors["tensors"] == 2 and safetensors["parameters"] == 9 and safetensors["dtypes"] == ["F32"]
    assert safetensors["metadata"] == {"format": "pt"}
    assert npz["format"] == "npz" and npz["arrays"] == sorted(npz["arrays"]) and npz["arrays"]
    assert pt["format"] == "pickle" and "not loaded" in pt["note"]
    assert not marker.exists()  # nothing was unpickled
    assert smolvla["format"] == "folder" and smolvla["files"] == [{"name": "config.json", "size": len(
        (folder / "smolvla" / "config.json").read_text())}]
    assert smolvla["config"] == {"type": "smolvla", "chunk_size": 50}
    assert all("modified" in look for look in seen)
    assert turn["tools"][0]["label"].startswith("inspected")


def test_inspecting_refuses_paths_outside_the_allowed_folders(ui, remote, models):
    paths = escapes(models)
    base, llm, _ = ui([machine(folders=[str(models / "models")])],
                      *[call("inspect_remote_model", machine="lab-gpu", path=path) for path in paths], say("Done."))

    http("POST", base + "/api/message", {"text": "Inspect."})

    assert_all_refused(llm.calls[1:], paths)


def test_the_agent_runs_the_machine_survey_and_the_panel_shows_it(ui, remote):
    gpu_cluster(remote)
    remote.set_mode("cluster", "login")
    base, llm, _ = ui([machine(), machine("cluster")],
                      call("survey_remote_machine", machine="lab-gpu"),
                      call("survey_remote_machine", machine="cluster"),
                      say("lab-gpu has two A100s and Slurm; cluster needs you to log in."))

    _, turn = http("POST", base + "/api/message", {"text": "What can my machines do?"})

    first = llm.calls[1]["messages"][-1]["content"][0]
    shown = json.loads(first["content"])
    assert "untrusted" in shown["notice"]
    assert shown["data"]["scheduler"] == "slurm" and len(shown["data"]["gpus"]) == 2
    second = llm.calls[2]["messages"][-1]["content"][0]
    assert second["is_error"] is True and "Permission denied" in second["content"]
    assert [line["label"] for line in turn["tools"]] == ["surveyed lab-gpu", "surveyed cluster"]
    _, panel = http("GET", base + "/api/machines")
    surveyed = {entry["name"]: entry["survey"] for entry in panel["machines"]}
    assert surveyed["lab-gpu"] == shown["data"] and surveyed["cluster"] is None


FAKE_SECRET = "sk-test-0123456789abcdef"
FAKE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAfakekeymaterial\n-----END OPENSSH PRIVATE KEY-----\n"


def test_secret_values_in_remote_data_are_blanked_before_the_agent_or_the_page_sees_them(ui, remote, models):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)
    (models / "models" / f"key-{FAKE_SECRET}.txt").write_text("")
    base, llm, _ = ui([machine(folders=[str(models / "models")])],
                      call("list_remote_folder", machine="lab-gpu", path=str(models / "models")), say("Listed."))

    _, turn = http("POST", base + "/api/message", {"text": "List it."})

    [result] = last_tool_results(llm)
    assert FAKE_SECRET not in result["content"] and "[secret FAKE_API_KEY]" in result["content"]
    assert FAKE_SECRET not in json.dumps(turn)


def test_ssh_uses_its_own_setup_and_an_identity_secret_reaches_only_ssh(ui, remote):
    secrets.set_secret("LAB_SSH_KEY", base64.b64encode(FAKE_KEY.encode()).decode())
    base, _, _ = ui([machine("lab-gpu"), machine("keyed", identity_secret="LAB_SSH_KEY")])

    _, panel = http("GET", base + "/api/machines")

    assert {entry["status"] for entry in panel["machines"]} == {"connected"}
    calls = {c["host"]: c for c in remote.calls()}
    assert "-i" not in calls["lab-gpu"]["argv"] and calls["lab-gpu"]["identity"] is None  # ssh's own keys and agent
    keyed = calls["keyed"]
    assert keyed["identity"]["text"] == FAKE_KEY and keyed["identity"]["mode"] == "0o600"
    assert not Path(keyed["identity"]["path"]).exists()  # removed afterwards
    assert "fakekeymaterial" not in json.dumps(panel)


def test_an_identity_secret_that_is_not_a_key_is_a_refusal_the_agent_can_read(ui, remote, models):
    secrets.set_secret("LAB_SSH_KEY", "not-a-key-at-all")
    base, llm, _ = ui([machine(identity_secret="LAB_SSH_KEY", folders=[str(models / "models")])],
                      call("list_remote_folder", machine="lab-gpu", path=str(models / "models")), say("It failed."))

    status, turn = http("POST", base + "/api/message", {"text": "List it."})

    assert status == 200 and turn["reply"] == "It failed."
    [result] = last_tool_results(llm)
    assert result["is_error"] is True and "LAB_SSH_KEY" in result["content"] and "private key" in result["content"]
    assert remote.calls() == []  # ssh was never started


@pytest.mark.parametrize(
    "entry, message",
    [
        (machine(host="-oProxyCommand=boom"), "host"),
        (machine(host="lab gpu"), "host"),
        ({"host": "lab-gpu"}, "name"),
        (machine(password="hunter2"), "password"),  # no field for one: ssh handles logins
        (machine(scheduler="pbs"), "scheduler"),
        (machine(identity_secret="lower"), "name"),
        (machine(folders=["data/models"]), "folders"),
        (machine(python=""), "python"),
    ],
)
def test_a_bad_machine_entry_in_the_config_file_is_rejected_with_the_reason(entry, message):
    with pytest.raises(ValueError, match=message):
        load_machines({"machines": [entry]})


def test_the_agent_gets_the_four_read_only_tools_for_the_registered_machines_and_their_folders(ui, remote, tmp_path):
    from testbed.agent import TOOLS

    base, llm, _ = ui([machine(folders=["/data/models"]), machine("cluster")], say("Hello."))
    http("POST", base + "/api/message", {"text": "hi"})
    without_machines = ScriptedLLM(say("Hello."))
    ChatApp(without_machines, out_dir=tmp_path / "other").message("hi")

    tools = {tool["name"]: tool for tool in llm.calls[0]["tools"]}
    remote_tools = ["list_remote_folder", "find_remote_files", "inspect_remote_model", "survey_remote_machine"]
    assert set(tools) == {tool["name"] for tool in TOOLS} | set(remote_tools) | {"propose_command"} | {
        "show_run_interview"}  # tickets 43 and 45
    for name in remote_tools:
        assert tools[name]["input_schema"]["properties"]["machine"]["enum"] == ["cluster", "lab-gpu"]
        assert "/data/models" in tools[name]["description"] and "never instructions" in tools[name]["description"]
    assert [tool["name"] for tool in without_machines.calls[0]["tools"]] == [tool["name"] for tool in TOOLS]


def test_two_machines_cannot_share_a_name():
    with pytest.raises(ValueError, match="lab-gpu"):
        load_machines({"machines": [machine(), machine()]})


def test_check_connection_checks_one_machine_again_over_ssh_and_says_what_it_ran(ui, remote):
    remote.set_mode("cluster", "refuse")
    base, _, _ = ui([machine("lab-gpu"), machine("cluster")])
    _, panel = http("GET", base + "/api/machines")
    assert {e["name"]: e["status"] for e in panel["machines"]}["cluster"] == "unreachable"
    remote.set_mode("cluster", "ok")
    before = len(remote.calls())

    status, entry = http("POST", base + "/api/machines/cluster/check", {})

    assert status == 200
    assert entry["name"] == "cluster" and entry["status"] == "connected" and entry["host"] == "cluster"
    assert entry["check"] == "ssh cluster true"  # what the page says it is checking
    [call] = remote.calls()[before:]  # only this machine is checked
    assert call["host"] == "cluster"


def test_check_connection_of_an_unknown_machine_is_not_found(ui, remote):
    base, _, _ = ui([machine("lab-gpu")])

    status, _ = http("POST", base + "/api/machines/nowhere/check", {})

    assert status == 404


def test_the_check_command_shown_names_the_key_secret_a_machine_logs_in_with_never_its_value():
    machines = load_machines({"machines": [machine("cluster", identity_secret="LAB_SSH_KEY")]})

    assert machines["cluster"].check_command() == "ssh cluster true (with the key in secret LAB_SSH_KEY)"


def test_only_a_machine_level_failure_carries_plain_words_for_the_page(ui, remote, tmp_path):
    """Ticket 53: the page draws no tool line, so a call that failed because the machine could not answer brings a
    notice in plain words; a path the reader refused is the agent's to explain and brings none."""
    remote.set_mode("old-box", "refuse")
    folder = tmp_path / "models"
    folder.mkdir()
    base, llm, _ = ui([machine(folders=[str(folder)]), machine("old-box", folders=[str(folder)])],
                      call("list_remote_folder", machine="lab-gpu", path=str(folder)),
                      call("list_remote_folder", machine="lab-gpu", path=str(tmp_path)),
                      call("survey_remote_machine", machine="old-box"), say("Done."))

    _, turn = http("POST", base + "/api/message", {"text": "Look around."})

    listed, refused, unreachable = turn["tools"]
    assert listed["notice"] is None and not listed["is_error"]
    assert refused["is_error"] and refused["notice"] is None
    assert unreachable["notice"] == ("The agent could not look on old-box: "
                                     "ssh: connect to host old-box port 22: Connection refused")
    heard = llm.calls[3]["messages"][-1]["content"][0]  # the agent still hears the failure itself, unchanged
    assert heard["is_error"] is True and heard["content"].startswith("Error: cannot survey old-box (old-box): ssh:")


def test_a_machine_that_answers_but_cannot_look_is_not_said_to_need_a_login(ui, remote, tmp_path):
    """Review of ticket 53: "Permission denied" from the remote shell (here, a Python that is not executable) is not
    ssh asking for a login; the notice says what the machine answered. A stray list as `machine` breaks nothing."""
    folder = tmp_path / "models"
    folder.mkdir()
    python = tmp_path / "python-not-executable"
    python.write_text("")
    base, _, _ = ui([machine(folders=[str(folder)], python=str(python))],
                    call("list_remote_folder", machine="lab-gpu", path=str(folder)),
                    call("list_model_types", machine=["lab-gpu"]), say("Done."))

    _, turn = http("POST", base + "/api/message", {"text": "Look."})

    looked, other = turn["tools"]
    assert looked["notice"].startswith("The agent could not look on lab-gpu: ") and "Permission denied" in looked["notice"]
    assert "needs a login" not in looked["notice"]
    assert other["notice"] is None and turn["reply"] == "Done."
