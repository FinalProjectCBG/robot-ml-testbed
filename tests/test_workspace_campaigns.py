"""Review each Workspace combination before any child can run."""
import json

from test_plugin_campaigns import arm_tasks
from test_plugin_models import POLICY, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, finished, simulators  # noqa: F401
from test_plugin_uploads import catalog  # noqa: F401


def test_campaign_requires_all_five_choices_and_invalidates_old_review(plugin_site, tmp_path):
    user = visitor(plugin_site())
    model = upload(user)[1]["id"]
    selection = {"models": [model], "simulator": "mock-sim", "environments": ["default"],
                 "tasks": ["default"], "attacks": ["sensor-noise"]}
    for field in selection:
        status, proposal = user.request("/api/campaign", selection)
        assert status == 200, proposal
        incomplete = selection.copy()
        del incomplete[field]
        assert user.request("/api/campaign", incomplete)[0] == 400
        assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))


def policies(site):
    arm_tasks(visitor(site("admin")))
    user = visitor(site())
    a = upload(user, name="A.npz")[1]["id"]
    b = upload(user, POLICY.with_name("bc_policy_poisoned.npz").read_bytes(), name="B.npz")[1]["id"]
    return user, {"models": [a, b], "simulator": "mock-sim", "environments": ["limited", "default"],
                  "tasks": ["reach", "home"], "attacks": ["sensor-noise"]}


def row_labels(rows):
    return [(p["model"]["name"], p["task"]["id"], p["preset"]["id"]) for p in rows]


def test_every_model_owns_its_ordered_tasks_skips_and_evidence(plugin_site, simulators, tmp_path):
    user, selection = policies(plugin_site)
    status, proposal = user.request("/api/campaign", selection)
    assert status == 200, proposal
    assert row_labels(proposal["pairs"]) == [
        ("A.npz", "reach", "limited"), ("A.npz", "reach", "default"),
        ("A.npz", "home", "limited"), ("A.npz", "home", "default"),
        ("B.npz", "reach", "limited"), ("B.npz", "reach", "default"),
        ("B.npz", "home", "limited"), ("B.npz", "home", "default")]
    assert [i for i, row in enumerate(proposal["pairs"]) if "reason" in row] == [2, 6]
    assert proposal["partial"] is True
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert user.request("/api/approve", dict(approval(proposal), partial=1))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    accepted = dict(approval(proposal), partial=True)
    status, run = user.request("/api/approve", accepted)
    assert status == 202, run
    assert user.request("/api/approve", accepted)[0] == 409
    state = finished(user, "/api/runs/" + run["id"])
    assert state["pairs"] == proposal["pairs"] and state["status"] == "complete"
    assert row_labels(state["results"]) == [
        ("A.npz", "reach", "limited"), ("A.npz", "reach", "default"), ("A.npz", "home", "default"),
        ("B.npz", "reach", "limited"), ("B.npz", "reach", "default"), ("B.npz", "home", "default")]
    assert len({child["report_url"] for child in state["results"]}) == 6
    saved = sorted(tmp_path.rglob("report.json"))
    assert len(saved) == 6
    for child, path in zip(state["results"], saved):
        report = child["report"]
        assert report["model"] == child["model"]
        assert json.loads(path.read_text())["model"]["sha256"] == report["model"]["sha256"]
        assert child["model"]["name"] in user.request(child["report_url"])[1]
        for entry in [report["baseline"], *report["scenarios"]]:
            assert user.request(entry["log_url"])[1] == (path.parent / entry["step_log"]).read_text()


def test_missing_model_inputs_skip_only_that_model_and_require_partial_approval(plugin_site):
    user = visitor(plugin_site())
    regular = upload(user)[1]["id"]
    camera = upload(user, POLICY.with_name("perception_policy.npz").read_bytes(), "Camera.npz")[1]["id"]
    selection = {"simulator": "mujoco", "environments": ["default"], "tasks": ["default"], "attacks": ["sensor-noise"]}
    for models in ([regular, camera], [camera, regular]):
        status, plan = user.request("/api/campaign", dict(selection, models=models))
        assert status == 200 and plan["partial"], plan
        assert plan["model"]["id"] == regular
        rows = {row["model"]["id"]: row for row in plan["pairs"]}
        assert rows[regular]["scenarios"] == ["sensor-noise"]
        assert "camera" in rows[camera]["reason"]
        assert user.request("/api/approve", approval(plan))[0] == 409
    status, error = user.request("/api/campaign", dict(selection, models=[camera]))
    assert status == 400 and "camera" in error["error"]
    assert user.request("/api/approve", dict(approval(plan), partial=True))[0] == 409


def test_missing_model_input_is_reported_for_every_requested_environment(plugin_site):
    user = visitor(plugin_site())
    camera = upload(user, POLICY.with_name("perception_policy.npz").read_bytes(), "Camera.npz")[1]
    settings = {"models": [camera["id"]], "simulator": "mujoco", "environments": ["default", "long-arm"],
                "tasks": ["default"], "attacks": ["sensor-noise"]}
    status, result = user.request("/api/campaign", settings)
    assert status == 400
    assert "Default" in result["error"] and "Long arm" in result["error"]
    assert result["error"].count("camera") == 2
    assert user.request("/api/approve", {})[0] == 409


def test_partial_review_summarizes_the_first_runnable_task_and_environment(plugin_site, simulators):
    arm_tasks(visitor(plugin_site("admin")))
    user = visitor(plugin_site())
    model = upload(user)[1]
    status, plan = user.request("/api/campaign", {"models": [model["id"]], "simulator": "mock-sim",
        "tasks": ["home", "reach"], "environments": ["limited"], "attacks": ["sensor-noise"]})
    assert status == 200 and plan["partial"]
    assert "reason" in plan["pairs"][0] and plan["pairs"][0]["task"]["id"] == "home"
    assert plan["task"]["id"] == "reach"
    status, run = user.request("/api/approve", dict(approval(plan), partial=True))
    assert status == 202
    state = finished(user, "/api/runs/" + run["id"])
    assert state["task"] == plan["task"] and state["preset"] == plan["preset"]
    status, plan = user.request("/api/campaign", {"models": [model["id"]], "simulator": "mock-sim",
        "tasks": ["home"], "environments": ["limited", "default"], "attacks": ["sensor-noise"]})
    assert status == 200 and plan["partial"] and plan["preset"]["id"] == "default"


def test_explicit_pairs_cover_only_the_selected_models_and_tasks(plugin_site, simulators):
    user, selection = policies(plugin_site)
    a, b = selection["models"]
    first = {"model": a, "task": "reach"}
    second = {"model": b, "task": "home"}
    status, proposal = user.request("/api/campaign", dict(selection, pairings=[first, second]))
    assert status == 200, proposal
    assert row_labels(proposal["pairs"]) == [
        ("A.npz", "reach", "limited"), ("A.npz", "reach", "default"),
        ("B.npz", "home", "limited"), ("B.npz", "home", "default")]
    assert "reason" in proposal["pairs"][2]
    for invalid in ([], [first], [first, first, second], [first, dict(second, task="reach")],
                    [first, second, dict(first, model="unknown")], [first, dict(second, task="default")],
                    [first, dict(second, task={})], [first, dict(second, path="anything")]):
        assert user.request("/api/campaign", dict(selection, pairings=invalid))[0] == 400
    assert user.request("/api/approve", dict(approval(proposal), partial=True))[0] == 409


def test_only_the_compatible_environment_runs_a_target_specific_attack(plugin_site, simulators, catalog):
    from test_plugin_groups import pair
    from test_plugin_simulators import enable
    from test_plugin_uploads import archive, changed, joint_files, preview

    user, selection = pair(plugin_site)
    admin = visitor(plugin_site("admin"))
    files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"target": [1, -.5]}})
    enable(admin, preview(admin, archive(files))[1])
    choice = {"models": [selection["model"]], "simulator": "grid-world", "environments": ["west", "east"],
              "tasks": ["reach"], "attacks": ["sensor-noise", "joint-drift"]}
    for environments in (["west", "east"], ["east", "west"], ["west"]):
        status, picker = user.request("/api/attacks", {"model": selection["model"], "simulator": "grid-world",
                                                       "environments": environments, "tasks": ["reach"]})
        assert status == 200
        if environments == ["west"]:
            assert "joint-drift" not in picker["available"] and "conflict" in picker["excluded"]["joint-drift"]
        else:
            assert picker["available"].count("joint-drift") == 1 and "joint-drift" not in picker["excluded"]
    status, proposal = user.request("/api/campaign", choice)
    assert status == 200, proposal
    west, east = proposal["pairs"]
    assert west["scenarios"] == ["sensor-noise"] and "conflict" in west["excluded"]["joint-drift"]
    assert east["scenarios"] == ["sensor-noise", "joint-drift"] and not east["excluded"]
    assert proposal["partial"] is True
    status, run = user.request("/api/approve", dict(approval(proposal), partial=True))
    assert status == 202
    west, east = finished(user, "/api/runs/" + run["id"])["results"]
    assert [entry["vulnerability"] for entry in west["report"]["scenarios"]] == ["sensor-noise"]
    assert [entry["vulnerability"] for entry in east["report"]["scenarios"]] == ["sensor-noise", "joint-drift"]
    status, proposal = user.request("/api/campaign", dict(choice, attacks=["joint-drift"]))
    assert status == 200 and "conflict" in proposal["pairs"][0]["reason"]
    status, error = user.request("/api/campaign", dict(choice, attacks=["joint-drift"], environments=["west"]))
    assert status == 400 and "conflict" in error["error"]
    assert user.request("/api/approve", dict(approval(proposal), partial=True))[0] == 409


def test_references_belong_to_each_model_even_when_upload_names_repeat(plugin_site, tmp_path):
    from test_workspace_references import BACKDOOR, CLEAN, two_clean_models

    user = visitor(plugin_site(model_catalog=two_clean_models()))
    a = upload(user)[1]["id"]
    b = upload(user, BACKDOOR.read_bytes())[1]["id"]
    choice = {"models": [a, b], "simulator": "mock-sim", "tasks": ["default"], "environments": ["default"],
              "attacks": ["backdoor-trigger", "sensor-noise"], "references": {b: "Clean reach"}}
    status, review = user.request("/api/campaign", choice)
    assert status == 200, review
    first, second = review["pairs"]
    assert first["reference"] is None and first["scenarios"] == ["sensor-noise"]
    assert "verified reference" in first["excluded"]["backdoor-trigger"]
    assert second["reference"] == CLEAN and second["scenarios"] == ["backdoor-trigger", "sensor-noise"]
    status, run = user.request("/api/approve", dict(approval(review), partial=True))
    assert status == 202, run
    first, second = finished(user, "/api/runs/" + run["id"])["results"]
    assert "reference" not in first["report"] and second["report"]["reference"] == CLEAN
    assert second["report"]["scenarios"][0]["reference_max_deviation"] > 2
    saved = [json.loads(path.read_text()) for path in sorted(tmp_path.rglob("report.json"))]
    assert "reference" not in saved[0]["request"] and saved[1]["reference"]["sha256"] == CLEAN["sha256"]
    for invalid in ({a: "Clean reach"}, {"missing": "Clean reach"}, {b: "new"}, {b: {"path": "other"}}, "Clean reach"):
        assert user.request("/api/campaign", dict(choice, references=invalid))[0] == 400


def test_approval_rechecks_skipped_model_files_and_all_task_definitions(plugin_site, simulators, tmp_path):
    user, selection = policies(plugin_site)
    a, b = selection["models"]
    paired = dict(selection, environments=["limited"],
                  pairings=[{"model": a, "task": "reach"}, {"model": b, "task": "home"}])
    status, proposal = user.request("/api/campaign", paired)
    assert status == 200 and "reason" in proposal["pairs"][1]
    skipped, = tmp_path.rglob(b + ".npz")
    original = skipped.read_bytes()
    skipped.write_bytes(POLICY.read_bytes())
    assert user.request("/api/approve", dict(approval(proposal), partial=True))[0] == 409
    skipped.write_bytes(original)
    status, proposal = user.request("/api/campaign", paired)
    assert status == 200
    (tmp_path / "task_definitions" / (proposal["pairs"][1]["task"]["revision"] + ".json")).write_text("{}")
    assert user.request("/api/approve", dict(approval(proposal), partial=True))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
