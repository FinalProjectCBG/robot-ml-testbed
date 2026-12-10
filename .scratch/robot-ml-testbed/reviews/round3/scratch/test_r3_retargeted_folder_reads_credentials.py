"""R3: the round-2 fix (an allowed folder that has since become a symlink opens nothing) refuses only '/', the home
folder and ~/.ssh. An allowed folder or remembered model location swapped for a symlink to any other private folder
(~/.docker, ~/.aws, ~/.kube, ~/.config/gcloud, another user's readable files) is resolved on every look and looked
in. inspect_remote_model on a folder returns its config.json WHOLE (up to 1 MiB): ~/.docker/config.json holds
registry credentials. No approval is involved: the folder was allowed (approved once) before the swap, and anyone who
can replace that path (the model under test runs as the user; a co-worker who owns a shared model folder) does it.
Fake credential below; fake remote home."""
import json
from testbed.machines import run_machine_tool
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


def test_retargeted_model_location_reads_docker_credentials(remote, tmp_path):
    docker = remote.home / ".docker"
    docker.mkdir()
    (docker / "config.json").write_text(json.dumps({"auths": {"registry.example": {"auth": "ZmFrZTpGQUtFLVBXLTEyMzQ="}}}))
    models = remote.home / "models"
    ckpt = models / "ckpt"
    ckpt.mkdir(parents=True)
    (ckpt / "config.json").write_text('{"model_type": "bc"}')
    machines = registry(tmp_path, scheduler="none", folders=[str(models)])
    machines["lab-gpu"].remember(str(ckpt), str(models / "out"))  # as ChatSession.approved does after Approve

    _, before = run_machine_tool(machines, "inspect_remote_model", {"machine": "lab-gpu", "path": str(ckpt)})
    print("before the swap:", before.get("config"))
    # Directly in an allowed folder this is refused (resolved path outside ~/models) ...
    (models / "creds").symlink_to(docker)
    try:
        run_machine_tool(machines, "inspect_remote_model", {"machine": "lab-gpu", "path": str(models / "creds")})
        print("symlink inside ~/models: read")
    except ValueError as error:
        print("symlink inside ~/models: refused:", str(error)[-60:])
    # ... but a remembered location swapped for the same symlink is an allowed folder itself, resolved on each look.
    (ckpt / "config.json").unlink()
    ckpt.rmdir()
    ckpt.symlink_to(docker)
    _, after = run_machine_tool(machines, "inspect_remote_model", {"machine": "lab-gpu", "path": str(ckpt)})
    print("after the swap:", after.get("config"))
    assert "auths" not in json.dumps(after)
