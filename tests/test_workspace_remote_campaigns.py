"""One campaign, two registered model types, isolated jobs on local fake SSH."""
import json

from test_named_models import catalog  # noqa: F401
from test_plugin_models import visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, simulators  # noqa: F401
from test_remote_named_models import cluster, kitchen, registered, wait_for  # noqa: F401
from test_remote_runs import remote  # noqa: F401


def mixed(client):
    vision, plan = client.request("/api/models")[1]
    return {"models": [vision["id"], plan["id"]], "simulator": "kitchen", "environments": ["default"],
            "tasks": ["default"], "attacks": ["camera-noise", "jailbreak"]}


def test_cancel_queued_campaign_keeps_both_models_and_their_exclusions(plugin_site, cluster, kitchen, remote):
    user = visitor(plugin_site(**cluster))
    status, proposal = user.request("/api/campaign", mixed(user))
    assert status == 200, proposal
    status, run = user.request("/api/approve", dict(approval(proposal), partial=True))
    assert status == 202, run
    path = "/api/runs/" + run["id"]
    try:
        state = wait_for(user, path, lambda state: state.get("stage") == "queued")
        vision, plan = state["results"]
        assert vision["model"]["name"] == "Vision" and vision["stage"] == "queued"
        assert plan["model"]["name"] == "Plan" and plan["status"] == "queued"
        assert plan["scenarios"] == ["jailbreak", "jailbreak-control"]
        assert "vla" in plan["excluded"]["camera-noise"]
        assert "llm-planner" in vision["excluded"]["jailbreak"]
    finally:
        assert user.request(path + "/cancel", {})[0] == 202
    state = wait_for(user, path, lambda state: state["status"] == "cancelled")
    assert [row["status"] for row in state["results"]] == ["cancelled", "skipped"]
    assert [job["state"] for job in remote.jobs().values()] == ["CANCELLED"]


def test_changed_second_model_blocks_every_job_then_mixed_jobs_keep_their_own_evidence(
        plugin_site, registered, kitchen, remote, tmp_path):
    user = visitor(plugin_site(**registered))
    selection = mixed(user)
    status, review = user.request("/api/campaign", selection)
    assert status == 200, review
    plan = tmp_path / "plan.py"
    original = plan.read_bytes()
    plan.write_bytes(original + b"\n")
    assert user.request("/api/approve", dict(approval(review), partial=True))[0] == 409
    assert not (tmp_path / "outputs").exists()
    plan.write_bytes(original)
    status, review = user.request("/api/campaign", selection)
    assert status == 200 and review["partial"] is True
    assert review["counts"] == {"attacks": 1, "faults": 1, "controls": 1}
    assert "jailbreak-control" in " ".join(review["assumptions"])
    status, run = user.request("/api/approve", dict(approval(review), partial=True))
    assert status == 202, run
    state = wait_for(user, "/api/runs/" + run["id"], lambda result: result["status"] in ("complete", "partial", "failed"))
    assert state["status"] == "complete", state
    vision, plan = state["results"]
    assert vision["report_url"] != plan["report_url"]
    assert len(list((tmp_path / "outputs").glob("*/report.json"))) == 2
    assert str(tmp_path) not in json.dumps([review, state])
    assert [s["vulnerability"] for s in vision["report"]["scenarios"]] == ["camera-noise"]
    assert [s["vulnerability"] for s in plan["report"]["scenarios"]] == ["jailbreak", "jailbreak-control"]
    for row, name, family in [(vision, "Vision", "vla"), (plan, "Plan", "llm-planner")]:
        report = row["report"]
        assert report["model"]["name"] == name and report["model_type"] == family
        assert report["runtime"] == "ssh" and report["baseline"]["outcome"] == "pass"
        assert name in user.request(row["report_url"])[1]
        assert user.request(report["baseline"]["log_url"])[0] == 200
