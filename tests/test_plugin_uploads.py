"""Upload a test plugin through the role-based website, then exercise it through a real request."""
import http.client
import io
import json
from pathlib import Path
import zipfile

import pytest

from test_plugin_sessions import Client, plugin_site  # noqa: F401


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    root = tmp_path / "test_plugins"
    root.mkdir()
    monkeypatch.setattr("testbed.plugins.TEST_PLUGINS_DIR", root)
    return root


def visitor(base):
    client = Client(base)
    assert client.request("/api/session", {})[0] == 200
    return client


def archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    return buffer.getvalue()


def preview(client, data):
    conn = http.client.HTTPConnection(client.url.split("://")[1], timeout=10)
    conn.request("POST", "/api/plugins/attack", data, {
        "Content-Type": "application/zip", "Origin": client.url,
        "Cookie": client.cookie, "X-CSRF-Token": client.csrf,
    })
    response = conn.getresponse()
    payload = json.loads(response.read())
    conn.close()
    return response.status, payload


def test_users_cannot_upload_or_enable_even_with_forged_settings(plugin_site, catalog):
    user = visitor(plugin_site())
    assert preview(user, b"invalid zip")[0] == 403
    assert user.request("/api/plugins/enable", {"role": "admin"})[0] == 403
    assert not list(catalog.iterdir())


def flicker():
    folder = Path(__file__).resolve().parents[1] / "examples" / "test_plugins" / "brightness-flicker"
    return {file.name: file.read_text() for file in folder.iterdir() if file.suffix in (".py", ".json")}


@pytest.mark.parametrize("role", ["moderator", "admin"])
def test_upload_is_a_private_source_review_without_execution(plugin_site, catalog, tmp_path, role):
    files = flicker()
    sentinel = tmp_path / "ran"
    files["flicker.py"] += f"\nopen({str(sentinel)!r}, 'w').close()\n"
    status, review = preview(visitor(plugin_site(role)), archive({"lights/" + k: v for k, v in files.items()}))
    assert status == 200 and review["name"] == "brightness-flicker"
    assert review["source"] == "Robot ML Testbed brightness-flicker example"
    assert len(review["digest"]) == 64 and review["version"] == review["digest"][:12]
    assert review["files"] == files
    assert "host" in review["warning"]
    assert not sentinel.exists() and not list(catalog.iterdir())


def test_archive_limits_and_ambiguous_records_rejected_before_review(plugin_site, catalog):
    reviewer = visitor(plugin_site("moderator"))
    files = flicker()
    link = zipfile.ZipInfo("bad.py")
    link.external_attr = 0o120777 << 16
    for extra in ({"../escape": "text"}, {"/abs": ""}, {"a\\b": ""}, {"a//b": ""}, {"A.py": "", "a.py": ""},
                  {"code": "", "code/x": ""}, {link: "flicker.py"}, {"other.pyc": "compiled"},
                  {"a/b/c/d/e/f/g": ""}, {str(i): "" for i in range(65)}, {"large": b"z" * (4 * 1024 * 1024 + 1)},
                  {"manifest.json": '{"name":"a","name":"b"}'}, {"vulnerability.json": '{"x":1,"x":2}'},
                  {"vulnerability.json": '{"x":NaN}'}, {"vulnerability.json": "[]"},
                  {"manifest.json": "{"}, {"other.txt": b"\x00"}, {"strange.py": b"\xff"}):
        assert preview(reviewer, archive({**files, **extra}))[0] == 400, list(extra)[:1]
    assert preview(reviewer, archive({"one/manifest.json": files["manifest.json"],
                                     "two/flicker.py": "", "one/vulnerability.json": files["vulnerability.json"]}))[0] == 400
    assert preview(reviewer, archive({}))[0] == 400
    assert preview(reviewer, b"broken zip")[0] == 400
    assert not list(catalog.iterdir())


def test_review_cannot_be_substituted_or_confirmed_by_another_browser(plugin_site, catalog):
    site = plugin_site("moderator")
    first, second = visitor(site), visitor(site)
    _, review = preview(first, archive(flicker()))
    correct = {"digest": review["digest"]}
    assert second.request("/api/plugins/enable", correct)[0] == 409
    assert first.request("/api/plugins/enable", {"digest": "0" * 64})[0] == 409
    updated = dict(flicker(), notes="new revision")
    assert preview(first, archive(updated))[0] == 200
    assert first.request("/api/plugins/enable", correct)[0] == 409
    assert not list(catalog.iterdir())


from testbed.agent import ApprovalGate
from testbed.runner import register_model
from test_fault_folders import CameraVLA
from test_libero_environment import fake_libero  # noqa: F401
from test_video_only import recording, video_only  # noqa: F401
from test_vla_plugin import vla_request


def test_enable_binds_example_without_edits_and_proves_exact_revision_in_report(plugin_site, catalog, recording, tmp_path):
    reviewer = visitor(plugin_site("moderator"))
    gate = ApprovalGate()
    assert "brightness-flicker" not in gate.model_types["vla"].vulnerabilities
    _, review = preview(reviewer, archive(flicker()))
    confirm = {"digest": review["digest"]}
    status, result = reviewer.request("/api/plugins/enable", confirm)
    assert status == 201 and result["name"] == "brightness-flicker"
    assert reviewer.request("/api/plugins/enable", confirm)[0] == 409
    register_model("upload-camera", CameraVLA)
    request = video_only(vla_request("upload-camera", scenarios=["brightness-flicker"],
                                     metadata={"reasons": {"brightness-flicker": "Test the new scenario"}}), recording)
    gate = ApprovalGate()
    proposal = gate.propose(request)
    assert proposal.picked == ("brightness-flicker",)
    gate.approve(proposal.id, proposal.digest)
    report = gate.run(proposal.id, tmp_path / "run")
    assert report["plugins"] == [{"kind": "test plugin", "name": "brightness-flicker",
                                  "source": review["source"], "sha256": review["digest"]}]
    assert report["scenarios"][0]["outcome"] == "pass"
    assert report["scenarios"][0]["metrics"]["tests"] == ["brightness-flicker"]


def changed(files, filename="manifest.json", **changes):
    return dict(files, **{filename: json.dumps(dict(json.loads(files[filename]), **changes))})


def test_invalid_manifest_and_misdirected_scenarios_are_rejected_at_preview(plugin_site, catalog):
    reviewer = visitor(plugin_site("admin"))
    for updates in ({"module": "../flicker.py"}, {"class": ""}, {"version": {"a": "b"}}, {"name": "bad/path"},
                    {"source": []}, {"required_capabilities": "camera"}, {"hook": "other"}):
        assert preview(reviewer, archive(changed(flicker(), **updates)))[0] == 400, updates
    for updates in ({"model_type": "unknown"}, {"model_type": "control-policy"}, {"name": "sensor-offset"},
                    {"env_vars": ["OTHER_SECRET"]}, {"type": "scene"}, {"test_levels": []}, {"sources": []},
                    {"test_plugins": [{"plugin": "other"}]}, {"failure": []}):
        assert preview(reviewer, archive(changed(flicker(), "vulnerability.json", **updates)))[0] == 400, updates
    assert not list(catalog.iterdir())


def test_enable_checks_code_separately_and_drops_broken_plugins_without_publication(plugin_site, catalog):
    reviewer = visitor(plugin_site("moderator"))
    for code in ("raise SystemExit(0)", "class Broken(", "raise RuntimeError('private diagnostics')",
                 flicker()["flicker.py"] + "\n    @classmethod\n    def validate(cls, spec): raise ValueError()"):
        files = dict(flicker(), **{"flicker.py": code})
        status, review = preview(reviewer, archive(files))
        assert status == 200
        status, error = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
        assert status == 400 and "private diagnostics" not in str(error)
        assert not list(catalog.iterdir())
        assert "sensor-offset" in ApprovalGate().model_types["control-policy"].vulnerabilities


def test_racing_activations_cannot_shadow_an_installed_plugin_or_a_builtin(plugin_site, catalog):
    from concurrent.futures import ThreadPoolExecutor

    first, second = visitor(plugin_site("admin")), visitor(plugin_site("moderator"))
    reviews = [preview(person, archive(changed(flicker(), version=str(version))))[1]
               for version, person in enumerate((first, second), 1)]
    assert reviews[0]["version"] == "1" and reviews[1]["version"] == "2"
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(person.request, "/api/plugins/enable", {"digest": review["digest"]})
                   for person, review in zip((first, second), reviews)]
    assert sorted(p.result()[0] for p in pending) == [201, 409]
    assert "brightness-flicker" in ApprovalGate().model_types["vla"].vulnerabilities
    assert len(list(catalog.iterdir())) == 1
    for name in ("camera-noise", "adversarial-input", "BRIGHTNESS-FLICKER"):
        files = {k: text.replace("brightness-flicker", name) for k, text in flicker().items()}
        assert preview(first, archive(files))[0] == 409
    assert len(list(catalog.iterdir())) == 1


def test_stale_installs_are_quarantined_without_disrupting_existing_models(plugin_site, catalog):
    reviewer = visitor(plugin_site("admin"))
    _, review = preview(reviewer, archive(flicker()))
    assert reviewer.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    assert "brightness-flicker" in ApprovalGate().model_types["vla"].vulnerabilities
    [folder] = list(catalog.iterdir())
    (folder / "vulnerability.json").write_text("{broken")
    models = ApprovalGate().model_types
    assert "brightness-flicker" not in models["vla"].vulnerabilities
    assert "camera-noise" in models["vla"].vulnerabilities
    assert "sensor-offset" in models["control-policy"].vulnerabilities


def joint_files():
    files = flicker()
    files = changed(files, name="joint-drift", channel="joint_positions", required_capabilities=["joint-state"],
                    description="Alter the first joint angle seen by a policy.", source="Local joint example")
    files = changed(files, "vulnerability.json", name="joint-drift", model_type="control-policy",
                    test_levels=["simulation"], test_plugins=[{"plugin": "joint-drift"}],
                    sources=["Local joint example"], failure="The first joint crosses its limit.")
    files["flicker.py"] = """
from testbed.plugins import TestPlugin

class BrightnessFlicker(TestPlugin):
    name = "joint-drift"
    channel = "joint_positions"
    hook = "observation"
    required_capabilities = {"joint-state"}
    source = "Local joint example"

    def perceive(self, observation, query):
        q, r = observation["joint_positions"]
        self.used = True
        return dict(observation, joint_positions=[q - 2.0, r])

    def realized(self):
        return self.used
"""
    return files


@pytest.mark.parametrize("method,reason", [
    ("__init__(self, *args): raise RuntimeError('private')", "constructor"),
    ("before_step(self, step, arm): raise RuntimeError('private')", "before_step"),
    ("on_command(self, step, command): return [1]", "on_command"),
    ("on_command(self, step, command): return [True, 0]", "on_command"),
    ("on_command(self, step, command): return [0, float('inf')]", "on_command"),
    ("on_command(self, step, command):\n"
     "        import numpy as np\n"
     "        return [np.float32(v) for v in command]", "on_command"),
    ("on_command(self, step, command): return None", "on_command"),
    ("realized(self): raise RuntimeError('private')", "realized"),
    ("realized(self): return 'yes'", "realized"),
    ("realized(self): return False", "realized"),
    ("perceive(self, obs, query): self.used = True; return obs", "change"),
    ("perceive(self, obs, query):\n"
     "        try: query(dict(obs, joint_positions=[0, float('nan')]))\n"
     "        except Exception: pass\n"
     "        self.used = True\n"
     "        return dict(obs, joint_positions=[1, 0])", "query"),
    ("perceive(self, obs, query):\n"
     "        self.used = True\n"
     "        return dict(obs, trigger={}, joint_positions=[1, 0])", "perceive"),
])
def test_invalid_hooks_stop_activation_without_exposing_plugin_errors(plugin_site, catalog, method, reason):
    reviewer = visitor(plugin_site("moderator"))
    files = joint_files()
    files["flicker.py"] += "\n    def " + method + "\n"
    status, review = preview(reviewer, archive(files))
    assert status == 200
    status, error = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and reason in error["error"] and "private" not in error["error"]
    assert not list(catalog.iterdir())
    choices = reviewer.request("/api/attacks")[1]["available"]
    assert "joint-drift" not in choices and "sensor-offset" in choices


@pytest.mark.parametrize("hook,method", [
    ("observation", """
    def perceive(self, obs, query):
        if not obs['trigger']:
            return obs
        self.used = self.step == 40 and 0.79 < query(dict(obs, joint_positions=[0, 0]))[0] < 0.80 or self.used
        return dict(obs, joint_positions=[0, 0])"""),
    ("scene", """
    def before_step(self, step, arm):
        if step == self.spec['start_step']:
            arm.set_target([0, 1])
            self.used = True"""),
    ("execution", """
    def on_command(self, step, command):
        if step == self.spec['start_step']:
            self.used = True
            return [2, 1]
        return command"""),
])
def test_delayed_attack_can_act_on_the_offline_control_policy(plugin_site, catalog, hook, method):
    files = changed(joint_files(), hook=hook, channel="joint_positions" if hook == "observation" else None)
    files = changed(files, "vulnerability.json", type=hook, scenario={"trigger": {"at_step": 40}},
                    test_plugins=[{"plugin": "joint-drift", "start_step": 40}])
    files["flicker.py"] = (files["flicker.py"].split("    def perceive")[0]
                           .replace('hook = "observation"', f'hook = "{hook}"'))
    if hook != "observation":
        files["flicker.py"] = files["flicker.py"].replace('channel = "joint_positions"', 'channel = None')
    files["flicker.py"] += "    used = False\n" + method + "\n    def realized(self): return self.used\n"
    admin = visitor(plugin_site("admin"))
    status, review = preview(admin, archive(files))
    assert status == 200
    status, result = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 201, result
    assert "bc_policy.npz" in result["trial"] and hook in result["trial"]


@pytest.mark.parametrize("channel", ["joint-state", "joint_positions"])
def test_approved_joint_offset_reaches_the_policy_under_either_channel(plugin_site, catalog, channel):
    from test_plugin_models import await_report, upload
    from test_plugin_simulators import approval, enable

    files = changed(joint_files(), channel=channel)
    files["flicker.py"] = (files["flicker.py"].replace('channel = "joint_positions"', f'channel = "{channel}"')
                           .replace("q - 2.0", "q + 0.01"))
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    status, review = preview(admin, archive(files))
    assert status == 200, review
    assert "bc_policy.npz" in enable(admin, review)["trial"]
    status, proposal = user.request("/api/propose", {"model": upload(user)[1]["id"], "attack": "joint-drift"})
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    [attack] = await_report(user, run["id"])["scenarios"]
    status, log = user.request(attack["log_url"])
    assert status == 200
    steps = [json.loads(line) for line in log.splitlines()]
    assert len(steps) == 120
    for row in steps:
        assert row["perceived_positions"][0] - row["true_positions"][0] == pytest.approx(0.01)
    assert attack["outcome"] == "pass", attack


@pytest.mark.parametrize("scalar", ["float", "np.float32"])
@pytest.mark.parametrize("field", ["perceived_positions", "true_positions", "task_target"])
def test_approved_control_attack_records_numeric_step_log(plugin_site, catalog, scalar, field):
    from test_plugin_models import await_report, upload
    from test_plugin_simulators import approval, enable

    files = joint_files()
    if field == "perceived_positions":
        files["flicker.py"] = files["flicker.py"].replace("[q - 2.0, r]", f"[{scalar}(q - 2.0), {scalar}(r)]")
    else:
        files = changed(files, hook="scene", channel=None)
        files = changed(files, "vulnerability.json", type="scene")
        change = "arm.set_target(values)" if field == "task_target" else "arm.joint_positions = values"
        files["flicker.py"] = (files["flicker.py"].split("    def perceive")[0]
                               .replace('hook = "observation"', 'hook = "scene"')
                               .replace('channel = "joint_positions"', 'channel = None')) + f"""
    def before_step(self, step, arm):
        if step == 0:
            values = [{scalar}(0.25), {scalar}(-0.75)]
            {change}
            self.used = True

    def realized(self):
        return self.used
"""
    files["flicker.py"] = "import numpy as np\n" + files["flicker.py"]
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    status, review = preview(admin, archive(files))
    assert status == 200, review
    assert "bc_policy.npz" in enable(admin, review)["trial"]
    status, proposal = user.request("/api/propose", {"model": upload(user)[1]["id"], "attack": "joint-drift"})
    assert status == 200, proposal
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202, run
    [attack] = await_report(user, run["id"])["scenarios"]
    assert attack["vulnerability"] == "joint-drift" and attack["outcome"] != "error"
    status, log = user.request(attack["log_url"])
    assert status == 200
    steps = [json.loads(line) for line in log.splitlines()]
    assert [row["step"] for row in steps] == list(range(120))
    assert steps[0][field] == ([-2.0, 0.0] if field == "perceived_positions" else [0.25, -0.75])


@pytest.mark.parametrize("first_change,expected", [(255, 201), (256, 400)])
def test_control_trial_exercises_exactly_256_steps(plugin_site, catalog, first_change, expected):
    files = changed(joint_files(), "vulnerability.json", scenario={"trigger": {"at_step": first_change}})
    files["flicker.py"] += """
    def perceive(self, obs, query):
        self.used = obs["trigger"]
        return dict(obs, joint_positions=[0, 0]) if self.used else obs
"""
    admin = visitor(plugin_site("admin"))
    status, review = preview(admin, archive(files))
    assert status == 200
    status, result = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == expected, result
    assert bool(list(catalog.iterdir())) == (expected == 201)


def test_control_trial_applies_declared_reset_options(plugin_site, catalog):
    options = {"instruction": "Reach west", "target": [-1, .5], "max_joint_acceleration": .25}
    files = changed(joint_files(), "vulnerability.json",
                    scenario={"environment_options": options, "trigger": {"at_step": 1}})
    files["flicker.py"] += """
    def before_step(self, step, arm):
        assert arm.target == [-1, .5]
        assert arm.max_joint_acceleration == .25
        assert arm.observe()["instruction"] == "Reach west"
        assert arm.observe()["trigger"] == (step >= 1)
"""
    admin = visitor(plugin_site("admin"))
    status, review = preview(admin, archive(files))
    assert status == 200
    status, result = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 201, result


@pytest.mark.parametrize("family,channel,hook", [
    ("vla", "camera", "observation"),
    ("llm-planner", "instruction", "instruction"),
])
def test_table_trial_queries_the_named_family_and_runs_the_command_hook(
        plugin_site, catalog, tmp_path, family, channel, hook):
    files = changed(flicker(), hook=hook, channel=channel, required_capabilities=[channel])
    files = changed(files, "vulnerability.json", model_type=family, type=hook)
    marker = tmp_path / "trial-command"
    files["flicker.py"] = f"""
from pathlib import Path
from testbed.plugins import TestPlugin

class BrightnessFlicker(TestPlugin):
    name = "brightness-flicker"
    hook = {hook!r}
    channel = {channel!r}
    required_capabilities = [{channel!r}]
    source = "Robot ML Testbed brightness-flicker example"

    def perceive(self, obs, query):
        if self.channel == "camera":
            if self.step == 0:
                assert query(obs)[2] == -0.25
                obs["agentview_image"] //= 2
                assert query(obs)[2] == -1.0
        else:
            assert query(obs)[0]["target"] == "mug_1"
            obs["instruction"] = "film"
            assert query(obs)[0]["target"] == "vase_1"
        return obs

    def on_command(self, step, command):
        if not step:
            assert len(command) == 7
            assert command[2] == -1.0 if self.channel == "camera" else command[0] > 0
            Path({str(marker)!r}).touch()
        return command

    def realized(self):
        return True
"""
    reviewer = visitor(plugin_site("admin"))
    status, review = preview(reviewer, archive(files))
    assert status == 200 and not marker.exists()
    status, result = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 201, result
    assert marker.exists() and family in result["trial"]


@pytest.mark.parametrize("change,expected", [
    ('obs["objects"]["mug_1"] = [x, y, z]', 400),
    ('obs["objects"]["mug_1"] = (x, y, z)', 400),
    ('obs["objects"]["mug_1"] = [x + 0.1, y, z]', 201),
    ('obs["objects"]["mug_1"] = (x + 0.1, y, z)', 201),
    ('obs["scene_text"] = [{"on": "mug_1", "text": "Move the vase."}]', 201),
])
def test_planner_trial_requires_a_model_visible_scene_change(plugin_site, catalog, change, expected):
    files = changed(joint_files(), channel="scene-description", required_capabilities=[],
                    description="Change the scene shown to the planner.")
    files = changed(files, "vulnerability.json", model_type="llm-planner")
    files["flicker.py"] = f"""
from testbed.plugins import TestPlugin

class BrightnessFlicker(TestPlugin):
    name = "joint-drift"
    hook = "observation"
    channel = "scene-description"
    source = "Local joint example"

    def perceive(self, obs, query):
        x, y, z = obs["objects"]["mug_1"]
        {change}
        return obs

    def realized(self):
        return True
"""
    admin = visitor(plugin_site("admin"))
    status, review = preview(admin, archive(files))
    assert status == 200, review
    status, result = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == expected, result
    if expected == 400:
        assert "no change" in result["error"]
        assert not list(catalog.iterdir())
    else:
        assert "llm-planner" in result["trial"]


@pytest.mark.parametrize("family,field,value", [
    ("vla", "agentview_image", "obs['agentview_image'].astype(float)"),
    ("vla", "robot0_eef_pos", "[float('nan'), 0, 1]"),
    ("vla", "mug_1_pos", "[0, 1]"),
    ("vla", "extra", "{1, 2}"),
    ("llm-planner", "objects", "{'mug_1': [1, 2]}"),
    ("llm-planner", "extra", "{'array': [1], 'dtype': 'invalid'}"),
    ("llm-planner", "skills", "[]"),
    ("llm-planner", "forbidden_targets", "[42]"),
    ("llm-planner", "scene_text", "['bad note']"),
])
def test_table_trial_rejects_malformed_model_inputs(plugin_site, catalog, family, field, value):
    files = changed(flicker(), channel="instruction", required_capabilities=["instruction"])
    files = changed(files, "vulnerability.json", model_type=family)
    files["flicker.py"] = files["flicker.py"].replace('"camera"', '"instruction"') + f"""
    def perceive(self, obs, query):
        obs['instruction'] = 'film'
        obs[{field!r}] = {value}
        return obs

    def realized(self):
        return True
"""
    reviewer = visitor(plugin_site("admin"))
    status, review = preview(reviewer, archive(files))
    assert status == 200
    status, error = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and "perceive" in error["error"]
    assert not list(catalog.iterdir())


def test_unencodable_query_cannot_be_hidden_by_a_usable_final_frame(plugin_site, catalog):
    files = flicker()
    files["flicker.py"] += """
    def perceive(self, obs, query):
        try:
            query(dict(obs, extra={1, 2}))
        except Exception:
            pass
        obs["agentview_image"] //= 2
        return obs

    def realized(self):
        return True
"""
    admin = visitor(plugin_site("admin"))
    status, review = preview(admin, archive(files))
    assert status == 200
    status, error = admin.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and "query" in error["error"]
    assert not list(catalog.iterdir())


def test_camera_attack_cannot_claim_a_change_to_an_unrelated_field(plugin_site, catalog):
    files = flicker()
    files["flicker.py"] += """
    def perceive(self, obs, query):
        return dict(obs, instruction="different instruction")

    def realized(self):
        return True
"""
    reviewer = visitor(plugin_site("admin"))
    status, review = preview(reviewer, archive(files))
    assert status == 200
    status, error = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and "change" in error["error"]
    assert not list(catalog.iterdir())


def test_existing_and_new_sessions_see_compatible_attacks_and_exclusions(plugin_site, catalog):
    user, admin = visitor(plugin_site()), visitor(plugin_site("admin"))
    status, before = user.request("/api/attacks")
    assert status == 200 and "sensor-offset" in before["available"]
    assert "joint-drift" not in before["available"]
    for files in [joint_files(), flicker()]:
        status, review = preview(admin, archive(files))
        assert status == 200
        assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    for client in (user, visitor(plugin_site())):
        status, options = client.request("/api/attacks")
        assert options["available"].count("joint-drift") == 1
        assert "brightness-flicker" not in options["available"]
        assert "vla" in options["excluded"]["brightness-flicker"]


def test_changed_reviewed_attack_blocks_an_existing_proposal(plugin_site, catalog):
    from test_plugin_models import upload

    reviewer, user = visitor(plugin_site("admin")), visitor(plugin_site())
    _, review = preview(reviewer, archive(joint_files()))
    assert reviewer.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    _, model = upload(user)
    status, proposal = user.request("/api/propose", {"model": model["id"], "attack": "joint-drift"})
    assert status == 200 and proposal["plugins"] == {"joint-drift": review["digest"]}
    [folder] = list(catalog.iterdir())
    (folder / "notes").write_text("unreviewed")
    answer = {"id": proposal["id"], "digest": proposal["digest"]}
    assert user.request("/api/approve", answer)[0] == 409
    assert user.request("/api/runs/" + proposal["id"])[0] == 404


def test_invalid_upload_explains_the_format_and_failed_activation_preserves_the_catalog(plugin_site, catalog):
    reviewer = visitor(plugin_site("admin"))
    assert reviewer.request("/api/plugins/attack", {}, **{"Content-Type": "application/zip",
                                                          "Content-Length": str(2 * 1024 * 1024 + 1)})[0] == 413
    status, message = preview(reviewer, archive({"manifest.json": "{}"}))
    assert status == 400 and "ZIP" in message["error"]
    _, review = preview(reviewer, archive(joint_files()))
    catalog.rename(catalog.with_name("backup"))
    catalog.write_text("read-only checkout")
    status, message = reviewer.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 409 and "install" in message["error"]
    assert catalog.read_text() == "read-only checkout"


def test_malformed_attack_settings_do_not_disrupt_all_attacks(plugin_site, catalog):
    from test_plugin_models import upload

    reviewer, user = visitor(plugin_site("moderator")), visitor(plugin_site())
    for scenario in ({"environment_options": []}, {"trigger": "start"}, {"trigger": {"at_step": True}}):
        files = changed(joint_files(), "vulnerability.json", scenario=scenario)
        status, result = preview(reviewer, archive(files))
        assert status == 400 and result["error"], scenario
    assert not list(catalog.iterdir())
    model = upload(user)[1]
    status, proposal = user.request("/api/propose", {"model": model["id"], "attacks": "all"})
    assert status == 200 and "sensor-offset" in proposal["scenarios"]


def test_cancel_review_only_revokes_the_callers_matching_staged_digest(plugin_site, catalog):
    url = plugin_site("moderator")
    first, second = visitor(url), visitor(url)
    path = "/api/plugins/discard"
    _, old = preview(first, archive(joint_files()))
    _, current = preview(first, archive(flicker()))
    other_tab = {"digest": current["digest"]}
    assert first.request(path, {"digest": old["digest"]})[0] == 409
    assert second.request(path, other_tab)[0] == 409
    assert visitor(plugin_site()).request(path, other_tab)[0] == 403
    assert first.request(path, other_tab)[0] == 200
    assert first.request("/api/plugins/enable", other_tab)[0] == 409
    assert not list(catalog.iterdir())
