"""R3: remote_read.wide() compares resolved paths as text, and os.path.realpath keeps the case it was given. On a
machine whose file system ignores case (macOS's default APFS, as this computer's, standing in for the remote one),
'~/.SSH' is ~/.ssh but is not refused as a model location or output folder: too_wide lists it only as 'outside'
(the approval card's 'joins the folders' line), and once approved the read-only tools list the keys folder."""
from testbed.machines import run_machine_tool
from test_remote_runs import private_secrets, registry, remote  # noqa: F401


def test_ssh_folder_in_other_case(remote, tmp_path):
    (remote.home / ".ssh").mkdir()
    (remote.home / ".ssh" / "id_ed25519").write_text("FAKE KEY FILE\n")
    machines = registry(tmp_path, scheduler="none", folders=[str(remote.home / "models")])
    machine = machines["lab-gpu"]
    print("too_wide(~/.ssh):", machine.too_wide([str(remote.home / ".ssh")]))
    print("too_wide(~/.SSH):", machine.too_wide([str(remote.home / ".SSH")]))
    machine.remember(str(remote.home / ".SSH"))  # as after Approve of a proposal with that output folder
    _, listed = run_machine_tool(machines, "list_remote_folder", {"machine": "lab-gpu", "path": str(remote.home / ".SSH")})
    print("listed:", listed["entries"])
    assert machine.too_wide([str(remote.home / ".SSH")])["refused"]
