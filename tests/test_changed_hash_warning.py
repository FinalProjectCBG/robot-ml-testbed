"""Ticket 69: a remote model may be hashed only inside its job, after the user approved the run. If its hash is not the
one that ran before in the conversation, and the user confirmed no fix, the run still finishes, and its report and the
conversation context carry a warning that names the earlier run and both hashes.

At the chat UI's HTTP API, with the scripted LLM and the fake remote machine of the ticket 68 tests. What the page
shows is in tests/test_changed_hash_warning_page.py.
"""
import json
import os
import shutil

from test_chat_agent import ROOT
from test_chat_ui import wait_for_run
from test_confirm_a_fix import (NEW_HASH, OLD_HASH, RETRAINED, cluster_model, fix_in_text, forget_hashes, on_lab_gpu,
                                proposing, sent_approval)
from test_conversation_context import approve, conversation, message
from test_remote_runs import private_secrets, remote  # noqa: F401  (two fixtures)
from test_run_interview import ui  # noqa: F401  (a fixture, (base URL, the app))

WARNING = (f"The model changed since R1, and no fix was confirmed: R1 tested the version with hash {OLD_HASH}, and this "
           f"run, R2, the one with hash {NEW_HASH}. Their results are for two different versions of the "
           "model.")


def run_it(base, text="Test my cluster model."):
    """Have the agent propose the next run, approve it, and wait until it has ended and is explained."""
    return wait_for_run(base, approve(base, message(base, text)["proposal"]), timeout=90)


def changed_in_job(base, remote, model, hash_known=False):
    """Run the model again, its file replaced after the proposal was made: only the job can find that out. Unless
    `hash_known`, the proposal could not tell the model's hash either."""
    if not hash_known:
        forget_hashes(remote)
    proposal = message(base, "Again.")["proposal"]
    assert fix_in_text(proposal) is None  # nothing known to have changed: the user is not asked for a confirmation
    shutil.copy(RETRAINED, model)
    return wait_for_run(base, approve(base, proposal), timeout=90)


def test_a_changed_hash_that_only_the_job_finds_leaves_the_run_going_and_is_a_warning_in_its_report(
        ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    first = run_it(base)

    second = changed_in_job(base, remote, model)

    assert second["state"] == "done" and second["error"] is None
    assert second["report"]["sha256"] == NEW_HASH
    assert "error" not in [one["outcome"] for one in [second["report"]["baseline"], *second["report"]["scenarios"]]]
    assert second["report"]["model_warning"] == WARNING
    assert first["report"]["model_warning"] is None


def test_the_saved_report_files_here_and_on_the_machine_carry_the_same_warning(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, app = ui(machines, *proposing(run, run))
    run_it(base)

    changed_in_job(base, remote, model)

    before, after = (app.runs[run_id]["folder"] for run_id in ("R1", "R2"))
    saved = json.loads((after / "report.json").read_text())
    assert saved["model"]["changed_since"] == {"run": "R1", "sha256": OLD_HASH, "warning": WARNING}
    copies = [json.loads(path.read_text()) for path in (tmp_path / "out").rglob("report.json")]
    assert [copy["model"].get("changed_since") for copy in copies if copy["model"]["sha256"] == NEW_HASH] == [
        saved["model"]["changed_since"]]
    head = (after / "report.md").read_text().split("## Baseline")[0]
    assert f"**Warning:** {WARNING}" in head  # above the results it is about
    assert "**Warning:**" not in (before / "report.md").read_text()


def test_the_agent_gets_the_warning_with_the_report_it_explains(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, app = ui(machines, *proposing(run, run))
    run_it(base)

    changed_in_job(base, remote, model)

    explain = app.session.llm.calls[-1]["messages"][-1]["content"]
    assert json.loads(explain.split("REPORT DATA (JSON):\n")[1])["model"]["changed_since"]["warning"] == WARNING


def runs_in_context(base):
    return [(run["id"], run["model"]["sha256"], run.get("changed_since")) for run in conversation(base)["runs"]]


def test_the_conversation_context_lists_the_change_with_the_run_it_was_found_in(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    run_it(base)

    changed_in_job(base, remote, model)

    assert runs_in_context(base) == [("R1", OLD_HASH, None),
                                     ("R2", NEW_HASH, {"run": "R1", "sha256": OLD_HASH, "warning": WARNING})]


def assert_no_warning(base, ended):
    assert ended["state"] == "done" and ended["report"]["model_warning"] is None
    assert conversation(base)["runs"][-1].get("changed_since") is None


def test_a_confirmed_fix_whose_hash_only_its_job_finds_is_no_warning(ui, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    run_it(base)
    shutil.copy(RETRAINED, model)
    proposal = message(base, "I retrained it. Test it again.")["proposal"]
    assert fix_in_text(proposal)["new"]["sha256"] is None

    assert sent_approval(base, proposal, confirm_fix=True)[0] == 200
    second = wait_for_run(base, "R2", timeout=90)

    assert second["report"]["sha256"] == NEW_HASH
    assert_no_warning(base, second)


def test_a_model_that_stays_the_same_is_no_warning(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    run_it(base)
    forget_hashes(remote)  # so its job takes the hash again

    again = run_it(base, "Again.")

    assert again["report"]["sha256"] == OLD_HASH
    assert_no_warning(base, again)


def test_going_back_to_a_version_that_already_ran_is_no_warning(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    kept = shutil.copy2(model, tmp_path / "kept.npz")
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run, run))
    run_it(base)
    assert changed_in_job(base, remote, model)["report"]["model_warning"] == WARNING

    proposal = message(base, "Once more.")["proposal"]
    shutil.copy(kept, model)  # the first version is put back before the job runs
    back = wait_for_run(base, approve(base, proposal), timeout=90)

    assert back["report"]["sha256"] == OLD_HASH
    assert_no_warning(base, back)


def test_a_hash_the_proposal_showed_but_the_job_did_not_find_is_the_same_warning(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    run_it(base)

    second = changed_in_job(base, remote, model, hash_known=True)

    assert second["state"] == "done" and second["report"]["verified"] is False
    assert second["report"]["model_warning"] == WARNING


def test_running_a_confirmed_fix_again_after_its_run_failed_before_hashing_it_is_no_warning(
        ui, remote, tmp_path, monkeypatch):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run, run))
    run_it(base)
    shutil.copy(RETRAINED, model)
    forget_hashes(remote)
    fix = message(base, "I retrained it. Test it again.")["proposal"]
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"lab-gpu": "refuse"}))
    assert sent_approval(base, fix, confirm_fix=True)[0] == 200
    assert wait_for_run(base, "R2", timeout=90)["report"]["sha256"] is None  # its job never started
    monkeypatch.delenv("FAKE_SSH_MODES")

    retry = message(base, "The machine is back. Again.")["proposal"]
    assert fix_in_text(retry) is None  # that file is the fix the user already confirmed
    third = wait_for_run(base, approve(base, retry), timeout=90)

    assert third["report"]["sha256"] == NEW_HASH
    assert_no_warning(base, third)


def test_the_warning_names_the_run_of_the_same_file_not_that_of_a_fix_elsewhere(ui, remote, tmp_path):
    model, machines = cluster_model(tmp_path)
    fixed = shutil.copy(ROOT / "models" / "bc_policy_backdoored.npz", model.with_name("fixed.npz"))
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, on_lab_gpu(tmp_path, fixed), run))
    run_it(base)
    assert sent_approval(base, message(base, "Test the fix.")["proposal"], confirm_fix=True)[0] == 200
    assert_no_warning(base, wait_for_run(base, "R2", timeout=90))

    third = changed_in_job(base, remote, model)

    assert third["report"]["model_warning"] == WARNING.replace("run, R2,", "run, R3,")


def test_a_run_whose_job_never_hashed_the_model_is_no_warning(ui, remote, tmp_path, monkeypatch):
    model, machines = cluster_model(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    run_it(base)
    os.utime(model, ns=(model.stat().st_atime_ns, model.stat().st_mtime_ns + 10**9))  # written again, the same
    elsewhere, _ = ui(machines, *proposing(run))  # and hashed again, by the job of another conversation
    run_it(elsewhere)
    proposal = message(base, "Again.")["proposal"]
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"lab-gpu": "refuse"}))

    failed = wait_for_run(base, approve(base, proposal), timeout=90)

    assert failed["report"]["sha256"] is None
    assert_no_warning(base, failed)
