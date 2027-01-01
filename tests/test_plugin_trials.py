"""Shared plugin review exercised with offline accounts and an enrolled HTTP worker fixture."""
import pytest

from test_account_access import demo_user
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_uploads import archive, catalog, joint_files, preview  # noqa: F401
from test_pool_jobs import claim, site, start  # noqa: F401


ENABLE = "/api/plugins/enable"
TRIAL = "/api/plugins/trial"


def test_trust_schedules_only_the_current_private_review_on_the_worker(site, catalog, tmp_path):
    admin, worker = site.admin, site.worker
    marker = tmp_path / "imported"
    files = joint_files()
    files["flicker.py"] += f"\r\nopen({str(marker)!r}, 'w').close()\r\n"
    status, review = preview(admin, archive(files))
    assert status == 200 and review["files"] == files
    approval = {"digest": review["digest"]}
    assert demo_user(site.base, "alex").request(ENABLE, approval)[0] == 409
    assert admin.request(ENABLE, {"digest": "a" * 64})[0] == 409
    assert admin.request(ENABLE, dict(approval, passed=True))[0] == 409
    assert not claim(worker) and not marker.exists()
    status, receipt = admin.request(ENABLE, approval)
    assert status == 202 and receipt["id"]
    assert "trust" in review["warning"].lower() and review["can_trial"] is True
    assert admin.request(ENABLE, approval)[0] == 409
    job = claim(worker)
    assert job["kind"] == "trial" and job["payload"] == {
        "kind": "attack", "name": "joint-drift", "digest": review["digest"], "files": files}
    assert start(worker, job)["remaining"] == 5
    assert not claim(worker) and not marker.exists() and not list(catalog.iterdir())
    assert "joint-drift" not in admin.request("/api/attacks")[1]["available"]


def queue(client, files=None):
    status, review = preview(client, archive(files or joint_files()))
    assert status == 200
    status, receipt = client.request(ENABLE, {"digest": review["digest"]})
    assert status == 202
    return receipt, review


def test_private_trial_updates_and_bad_results_leave_the_attack_disabled(site, catalog):
    from test_pool_jobs import approved_user, finish

    admin, worker = site.admin, site.worker
    user, _ = approved_user(site)
    receipt, _ = queue(admin)
    assert user.request(TRIAL, receipt)[0] == 403
    assert demo_user(site.base, "alex").request(TRIAL, receipt)[0] == 404
    assert admin.request(TRIAL, dict(receipt, passed=True))[0] == 404
    assert admin.request(TRIAL, receipt)[1]["status"] == "queued"
    job = claim(worker)
    assert admin.request(TRIAL, receipt)[1]["status"] == "preparing"
    start(worker, job)
    assert admin.request(TRIAL, receipt)[1]["status"] == "running"
    finish(worker, job, passed=True, detail="private machine /users/reviewer")
    status, result = admin.request(TRIAL, receipt)
    assert status == 409 and "isolated" in result["error"] and "disabled" in result["error"]
    assert "private" not in str(result) and "Bench" not in str(result)
    assert "joint-drift" not in user.request("/api/attacks")[1]["available"]
    assert queue(admin)[0] != receipt


@pytest.fixture
def moderator(site):
    from test_account_decisions import account, decision
    from test_pool_jobs import approved_user

    approved_user(site)
    admin = site.admin
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    return demo_user(site.base)


def test_moderator_enables_exact_passed_attack_for_others_without_executing_it(
        site, moderator, catalog, tmp_path):
    from test_pool_jobs import finish
    from testbed.plugin_uploads import archive_files

    marker = tmp_path / "imported"
    files = joint_files()
    files["flicker.py"] += f"\r\nopen({str(marker)!r}, 'w').close()\r\n"
    receipt, review = queue(moderator, files)
    job = claim(site.worker)
    start(site.worker, job)
    finish(site.worker, job, passed=True)
    status, result = moderator.request(TRIAL, receipt)
    assert status == 201 and result["name"] == "joint-drift" and result["digest"] == review["digest"]
    assert "passed" in result["trial"]
    assert "joint-drift" in site.admin.request("/api/attacks")[1]["available"]
    lookup = {"model_type": "control-policy", "name": "joint-drift", "digest": review["digest"]}
    import json
    from urllib.request import Request, urlopen
    headers = {"Cookie": site.admin.cookie, "Origin": site.base,
               "X-CSRF-Token": site.admin.csrf, "Content-Type": "application/json"}
    with urlopen(Request(site.base + "/api/admin/attacks/download", json.dumps(lookup).encode(), headers),
                 timeout=10) as response:
        status, exported = response.status, response.read()
    assert status == 200 and archive_files(exported) == files
    assert preview(site.admin, archive(files))[0] == 409
    assert moderator.request("/api/plugins/task", {})[0] == 403
    assert not marker.exists() and not list(catalog.iterdir())


def test_admin_trial_shares_simulator_metadata_and_named_environment(site, moderator, simulators, tmp_path):
    from test_plugin_simulators import grid, preset, preview_simulator
    from test_pool_jobs import finish

    admin, worker = site.admin, site.worker
    marker = tmp_path / "imported"
    files = grid()
    files["grid_world.py"] += f"\nopen({str(marker)!r}, 'w').close()\n"
    status, review = preview_simulator(admin, files)
    assert status == 200
    status, receipt = admin.request(ENABLE, {"digest": review["digest"]})
    assert status == 202
    assert "grid-world" not in moderator.request("/api/simulators")[1]
    job = claim(worker)
    assert job["payload"] == {"kind": "simulator", "name": "grid-world", "files": files, "digest": review["digest"]}
    start(worker, job)
    finish(worker, job, passed=True)
    assert admin.request(TRIAL, receipt)[0] == 201
    assert preview_simulator(moderator, files)[0] == 409
    assert moderator.request("/api/plugins/environment", preset())[0] == 403
    status, data = admin.request("/api/plugins/environment", preset())
    assert status == 200 and admin.request(ENABLE, {"digest": data["digest"]})[0] == 201
    assert moderator.request("/api/simulators")[1]["grid-world"][1]["label"] == "East target"
    assert not marker.exists() and not list(simulators.iterdir())


def test_worker_receives_only_selected_enabled_packages_and_damage_stops_reuse(site, catalog, simulators):
    from test_plugin_simulators import grid, preview_simulator
    from test_pool_jobs import finish
    from testbed.pool_jobs import JobSpec, Needs

    admin, worker = site.admin, site.worker
    receipt, attack = queue(admin)
    packages = []
    for kind in ("attack", "simulator"):
        if kind == "simulator":
            status, simulator = preview_simulator(admin, grid())
            assert status == 200
            status, receipt = admin.request(ENABLE, {"digest": simulator["digest"]})
            assert status == 202
        job = claim(worker)
        packages.append(job["payload"])
        start(worker, job)
        finish(worker, job, passed=True)
        assert admin.request(TRIAL, receipt)[0] == 201

    from testbed.plugin_trials import selected_packages

    root = site.server.catalog_root
    request = {"model_type": "control-policy", "environment": "grid-world",
               "scenarios": ["sensor-offset", "joint-drift"]}
    payload = {"plugins": selected_packages(root, request)}
    site.server.jobs.submit(site.visit, "review", [JobSpec(Needs(1, 1024), payload)])
    assert claim(worker)["payload"]["plugins"] == packages
    assert selected_packages(root, dict(request, environment="mock-sim")) == packages[:1]
    assert selected_packages(root, dict(request, scenarios=["sensor-offset"])) == packages[1:]
    for directory, review, filename in (("test_plugins", attack, "flicker.py"),
                                         ("simulators", simulator, "grid_world.py")):
        path = root / directory / ("upload-" + review["digest"]) / filename
        path.write_text("changed")
        with pytest.raises(ValueError):
            selected_packages(root, request)
        path.write_bytes(review["files"][filename].encode())


@pytest.mark.parametrize("replace", [False, True])
def test_discard_or_replacement_revokes_trial_and_late_result(site, catalog, replace):
    from test_pool_jobs import event, finish
    from testbed.worker_client import WorkerError

    admin, worker = site.admin, site.worker
    receipt, review = queue(admin)
    job = claim(worker)
    start(worker, job)
    if replace:
        status, changed = preview(admin, archive(dict(joint_files(), notes="new review")))
        assert status == 200 and changed["digest"] != review["digest"]
    else:
        assert admin.request("/api/plugins/discard", {"digest": review["digest"]})[0] == 200
    assert event(worker, job, "poll")["stop"]
    with pytest.raises(WorkerError):
        finish(worker, job, passed=True)
    event(worker, job, "failure", cleaned=True)
    assert admin.request(TRIAL, receipt)[0] == 404
    assert "joint-drift" not in admin.request("/api/attacks")[1]["available"]
    if replace:
        assert admin.request(ENABLE, {"digest": changed["digest"]})[0] == 202
        assert claim(worker)["payload"]["files"]["notes"] == "new review"
