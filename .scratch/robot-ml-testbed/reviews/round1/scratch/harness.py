"""Shared scratch harness: fake ssh / slurm from the repo's tests, fake secrets file, temp dirs."""
import os, sys, tempfile
from pathlib import Path

R = os.environ["R"]
sys.path.insert(0, os.path.join(R, "tests"))
sys.path.insert(0, R)


class MP:
    def setenv(self, k, v):
        os.environ[k] = v


def setup(name):
    tmp = Path(tempfile.mkdtemp(prefix=f"bh-{name}-"))
    os.environ["ROBOT_TESTBED_ENV_FILE"] = str(tmp / "secrets" / ".env")  # FAKE secrets only
    import test_remote_runs as trr
    remote = trr.Remote(tmp, MP())
    return tmp, remote, trr
