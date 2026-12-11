"""Ticket 48: the fake remote machine in Docker, its key folder, its fake Slurm, and the remote demo.

Fast tests need no Docker: the remote machine entry's own ssh config file (`ssh_config`, given to
ssh as `-F`), the key folder and the files written there (never in ~/.ssh), the docker commands
the start and stop script gives (a fake `docker` first on PATH), and the fake Slurm commands that go
into the image, run here. The one test that needs the real container is skipped unless Docker
answers and the image is built.
"""
import json
import os
import sys
from pathlib import Path

import pytest

from testbed.machines import load_machines
from test_remote_machines import private_secrets, remote  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent


def test_a_machine_entry_with_its_own_ssh_config_file_gives_ssh_that_file(remote, tmp_path):  # noqa: F811
    config = tmp_path / "fake-server" / "ssh_config"
    machines = load_machines({"machines": [{"name": "fake-server", "host": "robot-testbed-fake-server",
                                            "ssh_config": str(config), "python": sys.executable}]})

    status = machines["fake-server"].check()

    [call] = remote.calls()
    argv = call["argv"]
    assert status == {"status": "connected"}
    assert argv[argv.index("-F") + 1] == str(config) and argv.index("-F") < argv.index("--")
    assert call["host"] == "robot-testbed-fake-server"


def test_a_machine_entry_without_an_ssh_config_file_leaves_ssh_its_own(remote, tmp_path):  # noqa: F811
    machines = load_machines({"machines": [{"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable}]})

    machines["lab-gpu"].check()

    assert "-F" not in remote.calls()[0]["argv"]


@pytest.mark.parametrize("value", ["ssh_config", "", 3, ["/a"]])
def test_an_ssh_config_that_is_not_an_absolute_path_is_refused(value):
    with pytest.raises(ValueError, match="ssh_config. must be an absolute path"):
        load_machines({"machines": [{"name": "m", "host": "m", "ssh_config": value}]})
