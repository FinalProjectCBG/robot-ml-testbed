"""Shared plugin review exercised with offline accounts and an enrolled HTTP worker fixture."""
import pytest

from test_account_access import account_site, demo_user  # noqa: F401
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


@pytest.fixture
def grid_lab(account_site, tmp_path, simulators, catalog):
    from test_account_decisions import first_admin
    from test_machine_pool import check_in, enroll
    from test_plugin_models import upload
    from test_plugin_simulators import grid
    from testbed.plugin_uploads import digest
    from testbed.worker_client import WorkerClient

    profiles = {"simulators": {digest(grid()): {"cpu": 1, "ram_mib": 1024, "gpu_mib": 0}}}
    base = account_site(offline_demo=True, pool_profiles=profiles)
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    check_in(base, identity, simulators=["mock-sim"])
    settings = dict(models=[upload(admin)[1]["id"]], environments=["default"], tasks=["default"],
                    simulator="grid-world", attacks=["sensor-offset"])
    return admin, WorkerClient(base, identity["token"]), settings


def test_worker_receives_only_selected_enabled_packages_and_damage_stops_reuse(grid_lab, tmp_path):
    from test_plugin_simulators import grid, preview_simulator
    from test_pool_jobs import event, finish
    from test_pool_workspace import launch

    admin, worker, settings = grid_lab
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

    both = dict(settings, attacks=["sensor-offset", "joint-drift"])
    for selection, expected in ((both, packages), (dict(both, simulator="mock-sim"), packages[:1]),
                                (settings, packages[1:])):
        launch(admin, selection)
        job = claim(worker)
        assert job["payload"]["plugins"] == expected
        assert "executor" in start(worker, job)
        event(worker, job, "failure", cleaned=True)

    for directory, review, filename in (("test_plugins", attack, "flicker.py"),
                                         ("simulators", simulator, "grid_world.py")):
        ticket = launch(admin, both)
        job = claim(worker)
        path = tmp_path / "demo-catalog" / directory / ("upload-" + review["digest"]) / filename
        path.write_text("changed")
        assert start(worker, job) == {"stop": True}
        event(worker, job, "failure", cleaned=True)
        assert admin.request("/api/runs/" + ticket)[1]["status"] == "invalid"
        assert admin.request("/api/campaign", both)[0] == 400
        assert not claim(worker)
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


TYPES = "/api/admin/attack-types"


def typed_attack(admin):
    from test_plugin_uploads import changed
    assert admin.request(TYPES, {"action": "create", "id": "lab-offset", "name": "Lab offset"})[0] == 200
    files = changed(joint_files(), "vulnerability.json", kind="attack")
    return changed(files, attack_type=["lab-offset"])


@pytest.mark.parametrize("stage", ["approval", "start", "publication"])
def test_the_reviewed_attack_type_must_still_match_at_each_step(site, moderator, catalog, stage):
    from test_pool_jobs import event, finish

    status, review = preview(moderator, archive(typed_attack(site.admin)))
    assert status == 200 and review["attack_types"] == {"lab-offset": "Lab offset"}
    rename = {"action": "rename", "id": "lab-offset", "name": "Other label"}
    approval = {"digest": review["digest"]}
    if stage == "approval":
        assert site.admin.request(TYPES, rename)[0] == 200
        assert moderator.request(ENABLE, approval)[0] == 409
        assert not claim(site.worker)
        return
    status, receipt = moderator.request(ENABLE, approval)
    assert status == 202
    job = claim(site.worker)
    if stage == "start":
        assert site.admin.request(TYPES, rename)[0] == 200
        assert start(site.worker, job) == {"stop": True}
        event(site.worker, job, "failure", cleaned=True)
    else:
        assert start(site.worker, job)["remaining"] == 5
        finish(site.worker, job, passed=True)
        assert site.admin.request(TYPES, rename)[0] == 200
    assert moderator.request(TRIAL, receipt)[0] == 409
    assert "joint-drift" not in site.admin.request("/api/attacks")[1]["available"]


def test_enabled_shared_attack_keeps_its_type_in_the_catalog(site, catalog):
    from test_pool_jobs import finish

    receipt, _ = queue(site.admin, typed_attack(site.admin))
    job = claim(site.worker)
    assert start(site.worker, job)["remaining"] == 5
    finish(site.worker, job, passed=True)
    assert site.admin.request(TRIAL, receipt)[0] == 201
    status, result = site.admin.request(TYPES, {"action": "delete", "id": "lab-offset"})
    assert status == 409 and "still uses" in result["error"]
    assert site.admin.request("/api/attacks")[1]["attack_types"]["lab-offset"] == "Lab offset"


@pytest.mark.parametrize("access", ["sign out", "role", "expiry"])
def test_passing_trial_cannot_publish_after_reviewer_loses_access(site, moderator, catalog, access):
    from test_account_decisions import account, decision
    from test_pool_jobs import finish

    receipt, _ = queue(moderator)
    job = claim(site.worker)
    assert start(site.worker, job)["remaining"] == 5
    finish(site.worker, job, passed=True)
    if access == "role":
        change = decision(account(site.admin), "role", role="user")
        assert site.admin.request("/api/admin/accounts", change)[0] == 200
    elif access == "expiry":
        site.now = 8 * 3600
    else:
        assert moderator.request("/api/end-session", {})[0] == 200
    assert moderator.request(TRIAL, receipt)[0] == 401
    fresh = demo_user(site.base)
    assert fresh.request(TRIAL, receipt)[0] in (403, 404)
    assert "plugin_trial" not in fresh.request("/api/session")[1]
    assert "joint-drift" not in fresh.request("/api/attacks")[1]["available"]


@pytest.mark.parametrize("problem", ["time limit", "lost isolation"])
def test_late_or_disqualified_worker_cannot_activate_and_reviewer_gets_recovery_steps(
        site, moderator, catalog, problem):
    from test_machine_pool import report
    from test_pool_jobs import event, finish
    from testbed.worker_client import WorkerError

    receipt, _ = queue(moderator)
    job = claim(site.worker)
    assert start(site.worker, job)["remaining"] == 5
    if problem == "time limit":
        site.now = 5
    else:
        site.worker.check_in(report(isolation=False, busy=1))
    with pytest.raises(WorkerError):
        finish(site.worker, job, passed=True)
    if problem == "time limit":
        assert moderator.request(TRIAL, receipt)[1]["status"] == "stopping"
        event(site.worker, job, "failure", cleaned=True)
    status, result = moderator.request(TRIAL, receipt)
    assert status == 409 and "disabled" in result["error"]
    assert "5 seconds" in result["error"] and "review the ZIP again" in result["error"]
    assert "worker" not in result["error"]
    assert "Bench" not in str(result) and "joint-drift" not in site.admin.request("/api/attacks")[1]["available"]
    if problem == "lost isolation":
        status, retry = preview(moderator, archive(joint_files()))
        assert status == 200 and not retry["can_trial"]
        assert moderator.request(ENABLE, {"digest": retry["digest"]})[0] == 503


@pytest.mark.parametrize("change", ["revoke", "lower RAM", "revoke with undersized peer"])
def test_no_capable_worker_after_passing_trial_blocks_publication(site, catalog, change):
    from test_machine_pool import manage
    from test_pool_jobs import finish, machine

    receipt, _ = queue(site.admin)
    job = claim(site.worker)
    start(site.worker, job)
    finish(site.worker, job, passed=True)
    registered, = site.admin.request("/api/admin/pool")[1]
    if change == "lower RAM":
        limits = dict(registered["limits"], ram_mib=512)
        assert manage(site.admin, registered, "limits", limits=limits) == 200
    else:
        if change == "revoke with undersized peer":
            machine(site, "Small", ram_mib=512)
        assert manage(site.admin, registered, "revoke") == 200
    code, reply = site.admin.request(TRIAL, receipt)
    assert code == 409 and "worker" in reply["error"].lower()
    assert "joint-drift" not in site.admin.request("/api/attacks")[1]["available"]


@pytest.mark.parametrize("stage", ["admission", "publication"])
@pytest.mark.parametrize("condition", ["failed cleanup", "reconnected", "busy"])
def test_quarantined_workers_do_not_count_as_busy_for_plugin_trials(site, moderator, catalog, stage, condition):
    from test_machine_pool import report
    from test_pool_jobs import event, finish

    admin, worker = site.admin, site.worker
    if stage == "publication":
        receipt, _ = queue(admin)
        job = claim(worker)
        start(worker, job)
        finish(worker, job, passed=True)
    else:
        status, review = preview(admin, archive(joint_files()))
        assert status == 200 and review["can_trial"]

    if condition == "failed cleanup":
        queue(moderator)
        other = claim(worker)
        start(worker, other)
        event(worker, other, "failure", cleaned=False)
    elif condition == "reconnected":
        site.now = 61
        worker.check_in(report(clean=False, fresh=False))
    else:
        worker.check_in(report(busy=3))
    busy = condition == "busy"
    inventory, = admin.request("/api/admin/pool")[1]
    assert not inventory["ready"] and inventory["cleanup_required"] is not busy
    if stage == "publication":
        assert admin.request(TRIAL, receipt)[0] == (201 if busy else 409)
    else:
        assert admin.request(ENABLE, {"digest": review["digest"]})[0] == (202 if busy else 503)
        if not busy:
            assert not preview(admin, archive(joint_files()))[1]["can_trial"]
    enabled = "joint-drift" in admin.request("/api/attacks")[1]["available"]
    assert enabled == (stage == "publication" and busy)


def test_operator_installation_does_not_count_as_a_shared_simulator_trial(grid_lab, simulators):
    from test_plugin_simulators import grid, preview_simulator

    admin, worker, settings = grid_lab
    files = grid()
    status, review = preview_simulator(admin, files)
    assert status == 200 and not claim(worker)
    folder = simulators / ("upload-" + review["digest"])
    folder.mkdir()
    for name, text in files.items():
        (folder / name).write_bytes(text.encode())
    code, result = admin.request("/api/campaign", settings)
    assert code == 400 and "plugin" in result["error"].lower()
    assert not claim(worker)
