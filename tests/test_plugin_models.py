"""The private website only tests model files owned by this session."""
import http.client
import json
from pathlib import Path

import pytest

from test_plugin_sessions import Client, plugin_site  # noqa: F401
from test_remote_machines import remote  # noqa: F401


POLICY = Path(__file__).resolve().parents[1] / "models" / "bc_policy.npz"
SHA = "0e070c7ffb1137dfed06d6955f6f9a98c1928e376102588af6ffaf2268261b1c"


def visitor(url):
    client = Client(url)
    assert client.request("/api/session", {})[0] == 200
    return client


def upload(client, data=None, name="Reach.npz"):
    conn = http.client.HTTPConnection(client.url.split("://")[1], timeout=10)
    options = {"Origin": client.url, "Cookie": client.cookie, "X-CSRF-Token": client.csrf,
               "Content-Type": "application/octet-stream", "X-Model-Name": name}
    conn.request("POST", "/api/models", POLICY.read_bytes() if data is None else data, options)
    response = conn.getresponse()
    payload = json.loads(response.read())
    conn.close()
    return response.status, payload


def test_uploads_are_private_named_and_stay_available_for_new_runs(plugin_site):
    url = plugin_site()
    first, second = visitor(url), visitor(url)
    status, model = upload(first)
    assert status == 201 and model["name"] == "Reach.npz"
    assert model["sha256"] == SHA and "path" not in model
    assert second.request("/api/models") == (200, [])
    assert upload(second)[1]["id"] != model["id"]
    assert first.request("/api/new-run", {})[0] == 200
    assert first.request("/api/models") == (200, [model])
    assert first.request("/api/end-session", {})[0] == 200
    assert first.request("/api/models")[0] == 401


def test_only_bounded_numeric_numpy_networks_enter_the_catalog(plugin_site):
    import io
    import zipfile

    import numpy as np

    def archive(**overrides):
        stream = io.BytesIO()
        arrays = {"W1": np.eye(2), "b1": np.zeros(2)}
        np.savez_compressed(stream, **{**arrays, **overrides})
        return stream.getvalue()

    client = visitor(plugin_site())
    assert upload(client, name="../policy.npz")[0] == 400
    assert client.request("/api/models", {}, **{"Content-Length": str(4 * 1024 * 1024 + 1),
                                               "Content-Type": "application/octet-stream",
                                               "X-Model-Name": "big.npz"})[0] == 413
    # A small archive claiming a large allocation in the NumPy header.
    inflated = io.BytesIO()
    with zipfile.ZipFile(inflated, "w") as bundle, zipfile.ZipFile(io.BytesIO(archive())) as policy:
        bundle.writestr("W1.npy", policy.read("W1.npy").replace(b"(2, 2)", b"(2, 999999999)"))
        bundle.writestr("b1.npy", policy.read("b1.npy"))
    for invalid in (b"not a policy", archive(W1=np.zeros((1024, 1025))),
                    archive(b1=np.array([1, 2], dtype=object)), archive(b1=np.array([1, np.nan])),
                    archive(b1=np.zeros(3)), archive(W1=np.zeros((2, 3)), b1=np.zeros(3)),
                    archive(W1=np.zeros((3, 2))), archive(W2=np.eye(3), b2=np.zeros(2)),
                    archive(input_keys=np.array(["file_path"])), archive(launch=np.eye(2)),
                    inflated.getvalue()):
        assert upload(client, invalid)[0] == 400
    assert client.request("/api/models") == (200, [])
    assert upload(client, archive())[0] == 201


def await_report(client, run):
    import time

    for _ in range(200):
        status, result = client.request(f"/api/runs/{run}")
        assert status == 200
        if result["status"] not in ("starting", "running"):
            assert result["status"] == "complete", result
            return result["report"]
        time.sleep(0.05)
    raise AssertionError("Test run did not finish")


def test_an_approved_policy_runs_once_in_its_own_session(plugin_site, tmp_path):
    url = plugin_site()
    first, second = visitor(url), visitor(url)
    model = upload(first)[1]
    upload(second)
    selection = {"model": model["id"], "attack": "sensor-offset"}
    assert second.request("/api/propose", selection)[0] == 404
    status, proposal = first.request("/api/propose", selection)
    assert status == 200, proposal
    assert proposal["model"] == model
    assert proposal["scenarios"] == ["sensor-offset"]
    assert str(tmp_path) not in json.dumps(proposal)
    approval = {"id": proposal["id"], "digest": proposal["digest"]}
    assert second.request("/api/approve", approval)[0] == 409
    assert first.request("/api/approve", dict(approval, digest="wrong"))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    status, run = first.request("/api/approve", approval)
    assert status == 202, run
    assert first.request("/api/approve", approval)[0] == 409
    assert second.request("/api/runs/" + run["id"])[0] == 404
    report = await_report(first, run["id"])
    assert report["model"] == model and report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["vulnerability"] == "sensor-offset"
    assert str(tmp_path) not in json.dumps(report)
    saved, = tmp_path.rglob("report.json")
    record = json.loads(saved.read_text())
    assert record["model"]["sha256"] == SHA
    assert record["request"]["model"]["source"] == "Reach.npz"
    assert (saved.parent / record["baseline"]["step_log"]).is_file()
    first.request("/api/end-session", {})
    assert first.request("/api/runs/" + run["id"])[0] == 401


def test_invalid_selections_and_stale_approvals_cannot_launch(plugin_site, tmp_path):
    client = visitor(plugin_site())
    model = upload(client)[1]
    selection = {"model": model["id"]}
    for settings in ({"path": "other.npz"}, {"launch_recipe": {}}, {"runtime": "ssh"}, {"attack": "unknown"},
                     {"env_vars": ["forbidden"]}, {"attack": ["sensor-offset"]}):
        assert client.request("/api/propose", dict(selection, **settings))[0] == 400
    proposal = client.request("/api/propose", selection)[1]
    approval = {key: proposal[key] for key in ("id", "digest")}
    assert client.request("/api/new-run", {})[0] == 200
    assert client.request("/api/approve", approval)[0] == 409
    proposal = client.request("/api/propose", selection)[1]
    approval = {key: proposal[key] for key in ("id", "digest")}
    file, = tmp_path.rglob("*.npz")
    file.write_bytes(POLICY.with_name("bc_policy_poisoned.npz").read_bytes())
    assert client.request("/api/approve", approval)[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def test_only_explicitly_allowed_machines_can_be_checked_in_this_session(plugin_site, remote, tmp_path, monkeypatch):
    from testbed.machines import load_machines

    config = {"machines": [{"name": "lab", "host": "private-host"}]}
    default = tmp_path / "registry.json"
    default.write_text(json.dumps(config))
    monkeypatch.setattr("testbed.machines.DEFAULT_CONFIG", default)
    blocked = visitor(plugin_site())
    assert blocked.request("/api/machines") == (200, {"allowed": [], "last": None})
    assert blocked.request("/api/machines", {"machine": "lab"})[0] == 404
    url = plugin_site(machines=load_machines(config))
    first, second = visitor(url), visitor(url)
    for name in ("private-host", "other", "ssh://user@host", "lab;ls"):
        assert first.request("/api/machines", {"machine": name})[0] == 404
    assert first.request("/api/machines", {"machine": "lab", "command": "whoami"})[0] == 400
    assert remote.calls() == []
    connected = {"machine": "lab", "status": "connected"}
    assert first.request("/api/machines", {"machine": "lab"}) == (200, connected)
    assert [call["host"] for call in remote.calls()] == ["private-host"]
    first.request("/api/new-run", {})
    assert first.request("/api/machines") == (200, {"allowed": ["lab"], "last": connected})
    assert second.request("/api/machines") == (200, {"allowed": ["lab"], "last": None})
    remote.set_mode("private-host", "login")
    assert second.request("/api/machines", {"machine": "lab"}) == (200, {"machine": "lab", "status": "needs login"})
    first.request("/api/end-session", {})
    assert first.request("/api/machines", {"machine": "lab"})[0] == 401


def test_private_site_operator_can_supply_a_dedicated_machine_list(tmp_path):
    import subprocess
    import sys

    config = tmp_path / "allowed.json"
    config.write_text(json.dumps({"machines": [{"name": "work", "host": "work-alias"}]}))
    args = ["scripts/chat_ui.py", "--plugin-role", "user", "--machines", str(config), "--port", "0", "--out", str(tmp_path)]
    with subprocess.Popen([sys.executable, "-u", *args], stdout=subprocess.PIPE, text=True) as server:
        try:
            site = visitor(server.stdout.readline().split()[3])
            assert site.request("/api/machines") == (200, {"allowed": ["work"], "last": None})
        finally:
            server.terminate()


# Widths 721 and 722 bracket the 4 MiB limit even when the zero weights compress to a few KiB.
@pytest.mark.parametrize("small,large", [(512, 1024), (721, 722)])
def test_compressed_policy_limit_uses_expanded_bytes_for_valid_networks(plugin_site, small, large):
    import io
    import zipfile

    import numpy as np

    client = visitor(plugin_site())
    limit = 4 * 1024 * 1024
    for width, expected in [(small, 201), (large, 400)]:
        buffer = io.BytesIO()
        np.savez_compressed(buffer, W1=np.zeros((2, width)), b1=np.zeros(width),
                            W2=np.zeros((width, width)), b2=np.zeros(width),
                            W3=np.zeros((width, 2)), b3=np.zeros(2))
        assert len(buffer.getvalue()) < limit
        with zipfile.ZipFile(buffer) as archive:
            expanded = sum(member.file_size for member in archive.infolist())
        assert (expanded > limit) == (expected == 400)
        status, response = upload(client, buffer.getvalue())
        assert status == expected, response
    assert len(client.request("/api/models")[1]) == 1
