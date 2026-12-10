"""Review round 3 (security): a remembered model location or output folder is looked in only while it still leads
where it led when it was allowed, and a credential folder is never looked in, whatever its name's case.

Tests use the fake remote machine of tests/test_remote_runs.py (its home is a folder here) and fake credentials.
"""
import json

import pytest

from testbed.machines import run_machine_tool
from testbed.run_interview import ModelRecords
from test_remote_runs import private_secrets, registry, remote  # noqa: F401  (fixtures)

FAKE_AUTH = {"auths": {"registry.example": {"auth": "ZmFrZTpGQUtFLVBXLTEyMzQ="}}}  # made up
CREDENTIAL_FOLDERS = [".docker", ".aws", ".kube", ".config/gcloud", ".gnupg", ".netrc"]


def docker_credentials(remote):
    docker = remote.home / ".docker"
    docker.mkdir()
    (docker / "config.json").write_text(json.dumps(FAKE_AUTH))
    return docker


def checkpoint(remote):
    ckpt = remote.home / "models" / "ckpt"
    ckpt.mkdir(parents=True)
    (ckpt / "config.json").write_text('{"model_type": "bc"}')
    return ckpt


def swap_for_symlink(folder, target):
    for file in folder.iterdir():
        file.unlink()
    folder.rmdir()
    folder.symlink_to(target)


def inspect(machines, path):
    return run_machine_tool(machines, "inspect_remote_model", {"machine": "lab-gpu", "path": str(path)})[1]


def test_a_remembered_model_location_swapped_for_a_symlink_to_docker_credentials_is_not_looked_in(remote, tmp_path):
    docker, ckpt = docker_credentials(remote), checkpoint(remote)
    machines = registry(tmp_path, scheduler="none", folders=[str(remote.home / "models")])
    machine = machines["lab-gpu"]
    machine.too_wide([str(ckpt), str(remote.home / "out")])  # what proposing checks, before the approval
    machine.remember(str(ckpt), str(remote.home / "out"))  # as after Approve
    assert inspect(machines, ckpt)["config"] == {"model_type": "bc"}

    swap_for_symlink(ckpt, docker)

    with pytest.raises(ValueError) as refused:
        inspect(machines, ckpt)
    assert "registry.example" not in str(refused.value)
    assert "no longer looked in" in str(refused.value) and str(ckpt) in str(refused.value)


def test_a_remembered_output_folder_swapped_for_a_symlink_to_another_folder_of_the_user_is_not_looked_in(
        remote, tmp_path):
    private = remote.home / "private"
    private.mkdir()
    (private / "notes.txt").write_text("private\n")
    out = remote.home / "out"
    out.mkdir()
    machines = registry(tmp_path, scheduler="none")
    machine = machines["lab-gpu"]
    machine.too_wide([str(out)])
    machine.remember(str(out))  # pinned to where it led when it was allowed: the folder itself

    swap_for_symlink(out, private)

    with pytest.raises(ValueError) as refused:
        run_machine_tool(machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(out)})
    assert "no longer looked in" in str(refused.value)


def test_a_remembered_folder_first_looked_in_and_then_swapped_is_not_looked_in(remote, tmp_path):
    # Remembered without a check this session (kept from an earlier one, as the model records do): pinned at the
    # first look, so a later swap is still seen.
    private = remote.home / "private"
    private.mkdir()
    out = remote.home / "out"
    out.mkdir()
    machines = registry(tmp_path, scheduler="none")
    machines["lab-gpu"].remember(str(out))
    assert run_machine_tool(machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(out)})[1]["entries"] == []

    swap_for_symlink(out, private)

    with pytest.raises(ValueError, match="no longer looked in"):
        run_machine_tool(machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(out)})


def test_where_an_allowed_folder_led_is_kept_in_the_model_record_for_later_sessions(remote, tmp_path):
    private = remote.home / "private"
    private.mkdir()
    out = remote.home / "out"
    out.mkdir()
    records = ModelRecords(tmp_path / "model-records.json")
    records.save("arm-policy", {})
    machine = registry(tmp_path, scheduler="none")["lab-gpu"]
    machine.too_wide([str(out)])
    machine.remember(str(out))
    records.keep_read_folders("arm-policy", "lab-gpu", [str(out)], machine.pins)

    swap_for_symlink(out, private)  # between sessions
    later = registry(tmp_path, scheduler="none")
    later["lab-gpu"].remember(*records.read_folders()["lab-gpu"], pins=records.read_folder_pins().get("lab-gpu"))

    with pytest.raises(ValueError, match="no longer looked in"):
        run_machine_tool(later, "list_remote_folder", {"machine": "lab-gpu", "path": str(out)})


@pytest.mark.parametrize("credentials", CREDENTIAL_FOLDERS)
def test_a_credential_folder_can_never_join_the_allowed_folders(remote, tmp_path, credentials):
    path = remote.home / credentials
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir() if credentials != ".netrc" else path.write_text("machine x login y password FAKE\n")
    machine = registry(tmp_path, scheduler="none")["lab-gpu"]

    found = machine.too_wide([str(path), str(remote.home / "out")])

    assert found["refused"] == [str(path)]


@pytest.mark.parametrize("credentials", [".docker", ".aws", ".kube", ".config/gcloud", ".gnupg"])
def test_a_remembered_folder_that_leads_into_a_credential_folder_from_the_start_is_not_looked_in(
        remote, tmp_path, credentials):
    target = remote.home / credentials
    target.mkdir(parents=True)
    (target / "config.json").write_text(json.dumps(FAKE_AUTH))
    link = remote.home / "models"
    link.symlink_to(target)
    machines = registry(tmp_path, scheduler="none")
    machines["lab-gpu"].remember(str(link))  # kept from an earlier session, never pinned

    with pytest.raises(ValueError) as refused:
        inspect(machines, link)
    assert "registry.example" not in str(refused.value)


def case_insensitive(folder):
    probe = folder / "Case-Probe"
    probe.mkdir()
    try:
        return (folder / "case-probe").exists()
    finally:
        probe.rmdir()


@pytest.mark.parametrize("name", [".SSH", ".Ssh", ".DOCKER", ".Aws"])
def test_a_keys_or_credential_folder_named_in_another_case_is_refused_where_names_ignore_case(remote, tmp_path, name):
    if not case_insensitive(remote.home):
        pytest.skip("this file system tells names apart by case: there the other name is another folder")
    real = remote.home / name.lower()
    real.mkdir()
    (real / "id_ed25519").write_text("FAKE KEY FILE\n")
    machines = registry(tmp_path, scheduler="none", folders=[str(remote.home / "models")])
    machine = machines["lab-gpu"]

    found = machine.too_wide([str(remote.home / name)])
    machine.remember(str(remote.home / name))  # as if it had been approved anyway

    assert found["refused"] == [str(remote.home / name)]
    with pytest.raises(ValueError) as refused:
        run_machine_tool(machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / name)})
    assert "id_ed25519" not in str(refused.value)


def test_the_chat_keeps_where_an_approved_runs_folders_led_and_a_later_session_looks_in_them_only_while_they_do(
        remote, tmp_path):
    from types import SimpleNamespace

    from testbed.chat_ui import ChatApp
    from test_chat_agent import ScriptedLLM

    private = remote.home / "private"
    private.mkdir()
    out = remote.home / "out"
    out.mkdir()
    records = tmp_path / "config" / "model-records.json"
    ModelRecords(records).save("arm-policy", {})
    app = ChatApp(ScriptedLLM(), out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"),
                  model_records=records)
    app.session.machines["lab-gpu"].too_wide([str(out)])  # as proposing checks it
    app.session.record_of["P1"] = "arm-policy"
    app.session.approved(SimpleNamespace(id="P1", request={"model": {"machine": "lab-gpu", "output_folder": str(out)}}))

    kept = json.loads(records.read_text())["model_records"]["arm-policy"]
    assert kept["read_folders"] == {"lab-gpu": [str(out)]}
    assert kept["read_folder_pins"] == {"lab-gpu": {str(out): str(out.resolve())}}
    swap_for_symlink(out, private)  # between sessions
    later = ChatApp(ScriptedLLM(), out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"),
                    model_records=records)

    with pytest.raises(ValueError, match="no longer looked in"):
        run_machine_tool(later.session.machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(out)})
