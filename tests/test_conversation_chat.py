"""Saved results at the signed-in Workspace and offline provider boundaries."""
import json

import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_chat import browser_workspace, lab  # noqa: F401
from test_conversation_history import LIST, campaign
from test_conversation_runs import evidence
from test_machine_pool import check_in, enroll
from test_plugin_models import upload
from test_pool_jobs import claim, finish, start
from test_pool_workspace import launch
from test_workspace_chat import CHAT, agent, ask, isolated_home  # noqa: F401
from testbed.worker_client import WorkerClient


@pytest.fixture
def worker(lab):
    base, admin, _ = lab
    identity = enroll(base, admin, "Private bench")
    check_in(base, identity, simulators=["mujoco"])
    return WorkerClient(base, identity["token"])


def complete_job(worker):
    job = claim(worker)
    start(worker, job)
    assert finish(worker, job, **evidence(job)) == {}


def context(agent):
    return json.loads(agent.received[-1]["messages"][0]["content"].splitlines()[-1])


def test_follow_up_after_sign_in_sends_only_measured_outcomes_and_unscored_status(lab, worker, agent):
    base, _, owner = lab
    model = upload(owner)[1]
    setup = dict(campaign(model), environments=["default", "long-arm"])
    ticket = launch(owner, setup)
    complete_job(worker)
    assert owner.request("/api/end-session", {})[0] == 200
    again = demo_user(base)
    item, = again.request(LIST)[1]
    assert again.request(LIST + "/" + item["id"] + "/open", {})[0] == 200
    agent.answer = {"intent": "answer", "answer": "Sensor offset passed on the default arm."}
    assert ask(again, "How did the arms do?")["preserve"]
    assert context(agent)["results"] == [
        {"model": "Reach.npz", "task": "reach the target", "environment": "Default", "status": "complete",
         "outcomes": {"baseline": "pass", "sensor-offset": "pass"}},
        {"model": "Reach.npz", "task": "reach the target", "environment": "Long arm", "status": "interrupted"},
    ]
    assert context(agent)["draft"] == setup
    private = (ticket, item["id"], model["sha256"], "Private bench", "true_positions", "steps-1.jsonl",
               "report_url", "replay_url", "log_url", "approved_by", "scene_sha256")
    assert not any(value in str(agent.received[-1]) for value in private)


def test_chat_catalog_and_results_follow_the_conversation_not_the_visit(lab, worker, agent, tmp_path):
    from worker_fixture import LINK

    _, admin, owner = lab
    (tmp_path / "empty").write_text("FIXTURE_MARKER=FirstStudy")
    previous = upload(owner, name="FirstStudy.npz")[1]
    first_run = launch(owner, campaign(previous))
    complete_job(worker)
    linked = owner.request("/api/model-links", {"link": LINK})[1]["model"]
    agent.answer = {"intent": "answer", "answer": "The baseline passed."}
    ask(owner, "Question from the first study")
    assert context(agent)["results"][0]["outcomes"]["baseline"] == "pass"
    assert not any(value in str(agent.received[-1]) for value in ("FirstStudy", "FIXTURE_MARKER"))
    assert owner.request("/api/new-run", {})[0] == 200

    upload(owner, name="Left.npz")
    upload(owner, name="Right.npz")
    upload(admin)
    for visitor in (owner, admin):
        conversation = visitor.request("/api/session")[1]["conversation"]
        status, _ = visitor.request(CHAT, {"conversation": conversation, "run": first_run, "message": "Explain it"})
        assert status == 404
    assert len(agent.received) == 1
    ask(owner, "What can we compare?")
    assert context(agent)["results"] == []
    assert {m["name"] for m in context(agent)["catalog"]["models"]} == {"Lab arm", "Left.npz", "Right.npz"}
    unrelated = (previous["id"], previous["name"], linked["id"], linked["name"], "Question from the first study")
    assert not any(value in str(agent.received[-1]) for value in unrelated)

    ask(owner, "Use " + LINK)
    assert linked["id"] not in str(agent.received[-1])


def test_question_in_chrome_uses_the_selected_run_and_keeps_the_newer_setup(lab, worker, agent, browser_workspace):
    from playwright.sync_api import expect
    from test_workspace_chat_page import say

    base, _, owner = lab
    model = upload(owner)[1]
    first = launch(owner, campaign(model))
    complete_job(worker)
    second = launch(owner, dict(campaign(model), attacks=["sensor-noise"]))
    complete_job(worker)
    page = browser_workspace(base)
    page.get_by_role("button", name="Reach.npz · Simulator task").click()
    picker = page.get_by_label("Run history")
    expect(picker).to_have_value(second)
    picker.select_option(first)
    expect(page.get_by_role("table")).to_contain_text("sensor-offset")

    def answer():
        row, = context(agent)["results"]
        outcome = row["outcomes"].get("sensor-offset", "unavailable")
        return {"intent": "answer", "answer": "Sensor offset outcome was " + outcome + "."}

    agent.answer = answer
    say(page, "How did sensor offset do on this run?")
    expect(page.locator("#chat-log")).to_contain_text("Sensor offset outcome was pass.")
    assert context(agent)["draft"]["attacks"] == ["sensor-noise"]
    assert context(agent)["results"][0]["outcomes"] == {"baseline": "pass", "sensor-offset": "pass"}
    expect(picker).to_have_value(first)
    expect(page.get_by_role("button", name="Approve and run")).not_to_be_visible()


def test_chat_summarizes_at_most_eight_jobs_without_limiting_the_saved_run(lab, worker, agent):
    _, _, owner = lab
    models = [upload(owner, name=f"Arm{i}.npz")[1] for i in range(9)]
    ticket = launch(owner, dict(campaign(models[0]), models=[model["id"] for model in models]))
    complete_job(worker)
    agent.answer = {"intent": "answer", "answer": "The first arm passed."}
    ask(owner, "How is the comparison going?", run=ticket)
    rows = context(agent)["results"]
    assert len(rows) == 8
    assert rows[0]["model"] == "Arm0.npz" and rows[0]["outcomes"]["sensor-offset"] == "pass"
    assert rows[-1]["model"] == "Arm7.npz" and rows[-1]["status"] == "queued"
    assert context(agent)["results_truncated"] is True
    assert len(owner.request("/api/runs/" + ticket)[1]["results"]) == 9


def test_large_scenario_set_keeps_baseline_and_marks_the_summary_as_incomplete(lab, worker, agent):
    from test_plugin_trials import TRIAL, queue
    from test_plugin_uploads import joint_files

    _, admin, owner = lab
    scenarios = [f"drift{i}" for i in range(9)]
    for name in scenarios:
        files = {path: source.replace("joint-drift", name) for path, source in joint_files().items()}
        receipt, _ = queue(admin, files)
        job = claim(worker)
        start(worker, job)
        finish(worker, job, passed=True)
        assert admin.request(TRIAL, receipt)[0] == 201
    ticket = launch(owner, dict(campaign(upload(owner)[1]), attacks=scenarios))
    complete_job(worker)
    assert len(owner.request("/api/runs/" + ticket)[1]["results"][0]["report"]["scenarios"]) == 9
    agent.answer = {"intent": "answer", "answer": "The baseline passed."}
    ask(owner, "Which tests passed?")
    row, = context(agent)["results"]
    assert set(row["outcomes"]) == {"baseline", "drift0", "drift1", "drift2", "drift3",
                                     "drift4", "drift5", "drift6", "drift7"}
    assert context(agent)["results_truncated"] is True
