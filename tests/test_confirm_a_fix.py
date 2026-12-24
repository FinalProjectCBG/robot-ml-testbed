"""Ticket 68: a changed version of the model already tested in the conversation runs only once the user confirms that
it is a fix. The testbed writes into the approved text which run the proposal is a fix of, with the old and new path
and hash; the confirmation is a value of its own, sent with the approval.

At the chat UI's HTTP API. The LLM is the scripted fake of the ticket 36 tests; the remote machine is the fake one of
tests/test_remote_runs.py. The page's part is in tests/test_confirm_a_fix_page.py, the terminal chat's in
tests/test_chat_agent.py.
"""
import json
import os
import shutil
import threading
import time
from contextlib import contextmanager

import testbed
import testbed.agent as agent

from test_chat_agent import ROOT, call, request, say
from test_chat_ui import http, wait_for_run
from test_conversation_context import approve, conversation, message
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ui  # noqa: F401  (a fixture, (base URL, the app))

TESTED, RETRAINED = ROOT / "models" / "bc_policy.npz", ROOT / "models" / "bc_policy_poisoned.npz"
# Their hashes, as `shasum -a 256` prints them.
OLD_HASH = "0e070c7ffb1137dfed06d6955f6f9a98c1928e376102588af6ffaf2268261b1c"
NEW_HASH = "777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813"


def policy_at(path, **extra):
    """A test request for the control policy in the file at `path`, on this computer."""
    return request(model={"adapter": "numpy-mlp", "path": str(path)}, **extra)


def proposing(*requests):
    """The script of an agent that proposes these requests, one per message; each is run and explained in between."""
    steps = []
    for one in requests:
        steps += [call("propose_request", request=one), say("Approve it to run."), say("Explained.")]
    return steps


def fix_in_text(proposal):
    """What the text the user approves says about the run this proposal is a fix of, if anything."""
    return json.loads(proposal["text"])["metadata"].get("fix_of")


def test_a_proposal_with_a_new_model_path_names_the_earlier_run_and_both_paths_and_hashes_in_the_approved_text(ui):
    base, _ = ui({}, *proposing(policy_at(TESTED), policy_at(RETRAINED)))
    first = message(base, "Test my policy.")["proposal"]
    wait_for_run(base, approve(base, first))

    proposal = message(base, "I retrained it. Test it again.")["proposal"]

    assert fix_in_text(first) is None
    assert fix_in_text(proposal) == {"run": "R1", "old": {"path": str(TESTED), "sha256": OLD_HASH},
                                     "new": {"path": str(RETRAINED), "sha256": NEW_HASH}}
    assert proposal["fix_of"] == fix_in_text(proposal)  # and as a field of its own, for the page


def sent_approval(base, proposal, **confirmation):
    return http("POST", base + "/api/approve",
                dict({"proposal": proposal["id"], "digest": proposal["digest"]}, **confirmation))


def run_ids(base):
    return [run["id"] for run in http("GET", base + "/api/state")[1]["runs"]]


def test_a_changed_model_runs_once_with_the_confirmation_and_not_at_all_without_it(ui):
    base, _ = ui({}, *proposing(policy_at(TESTED), policy_at(RETRAINED)))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    proposal = message(base, "I retrained it. Test it again.")["proposal"]

    for missing in ({}, {"confirm_fix": False}, {"confirm_fix": "yes"}):
        assert sent_approval(base, proposal, **missing) == (400, {"error": (
            "P2 is for a changed model. Nothing runs until you confirm that it is a fix of the model tested in R1. If "
            "it is another model, it needs its own conversation: start it with New run (in the terminal chat: quit and "
            "start it again).")})
    assert run_ids(base) == ["R1"]

    status, started = sent_approval(base, proposal, confirm_fix=True)
    assert (status, started) == (200, {"run": "R2"})
    assert wait_for_run(base, "R2")["report"]["sha256"] == NEW_HASH
    assert sent_approval(base, proposal, confirm_fix=True)[0] == 400  # one approval, one run
    assert run_ids(base) == ["R1", "R2"]


def test_a_new_hash_at_the_same_path_needs_the_confirmation_and_the_state_then_lists_both_runs_with_their_hashes(
        ui, tmp_path):
    model = tmp_path / "policy.npz"
    shutil.copy(TESTED, model)
    base, _ = ui({}, *proposing(policy_at(model), policy_at(model)))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    shutil.copy(RETRAINED, model)

    proposal = message(base, "I retrained it. Test it again.")["proposal"]

    assert fix_in_text(proposal) == {"run": "R1", "old": {"path": str(model), "sha256": OLD_HASH},
                                     "new": {"path": str(model), "sha256": NEW_HASH}}
    assert sent_approval(base, proposal)[0] == 400 and run_ids(base) == ["R1"]
    assert sent_approval(base, proposal, confirm_fix=True) == (200, {"run": "R2"})
    wait_for_run(base, "R2")
    assert [(run["id"], run["state"], run["model"]["path"], run["model"]["sha256"])
            for run in conversation(base)["runs"]] == [("R1", "done", str(model), OLD_HASH),
                                                       ("R2", "done", str(model), NEW_HASH)]


def test_going_back_to_a_version_that_already_ran_needs_no_confirmation_but_another_path_or_hash_pair_does(ui, tmp_path):
    model, fixed = tmp_path / "policy.npz", tmp_path / "fixed.npz"
    shutil.copy(TESTED, model)
    shutil.copy(RETRAINED, fixed)
    base, _ = ui({}, *proposing(policy_at(model), policy_at(fixed), policy_at(model)),
                 call("propose_request", request=policy_at(model)), say("Approve it to run."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    assert sent_approval(base, message(base, "Test the fix.")["proposal"], confirm_fix=True)[0] == 200
    wait_for_run(base, "R2")

    back = message(base, "Test the first one again.")["proposal"]

    assert fix_in_text(back) is None and back["fix_of"] is None
    wait_for_run(base, approve(base, back))
    assert run_ids(base) == ["R1", "R2", "R3"]
    shutil.copy(RETRAINED, model)  # that path ran, and so did that hash, but never together
    mixed = message(base, "I copied the fix over the first one.")["proposal"]
    assert fix_in_text(mixed) == {"run": "R3", "old": {"path": str(model), "sha256": OLD_HASH},  # the latest run
                                  "new": {"path": str(model), "sha256": NEW_HASH}}


def test_a_model_with_no_hash_is_compared_by_its_name(ui):
    obeying, triggered = (request(model=name) for name in ("obeying-stand-in", "triggered-stand-in"))
    base, _ = ui({}, *proposing(obeying, obeying, triggered))
    wait_for_run(base, approve(base, message(base, "Test the stand-in.")["proposal"]))

    same = message(base, "Again.")["proposal"]
    assert fix_in_text(same) is None
    wait_for_run(base, approve(base, same))
    other = message(base, "Now the other one.")["proposal"]

    assert fix_in_text(other) == {"run": "R2", "old": {"name": "obeying-stand-in"}, "new": {"name": "triggered-stand-in"}}
    assert sent_approval(base, other)[0] == 400 and run_ids(base) == ["R1", "R2"]


def test_a_model_file_after_a_stand_in_model_is_a_changed_model(ui):
    base, _ = ui({}, *proposing(request(model="obeying-stand-in"), policy_at(TESTED)))
    wait_for_run(base, approve(base, message(base, "Test the stand-in.")["proposal"]))

    proposal = message(base, "Now the real one.")["proposal"]

    assert fix_in_text(proposal) == {"run": "R1", "old": {"name": "obeying-stand-in"},
                                     "new": {"path": str(TESTED), "sha256": OLD_HASH}}


def test_only_the_testbed_writes_which_run_a_proposal_is_a_fix_of(ui):
    forged = {"run": "R7", "old": {"path": "/old", "sha256": "0" * 64}, "new": {"path": "/new", "sha256": "1" * 64}}
    claims = dict(request()["metadata"], fix_of=forged, confirm_fix=True)
    base, _ = ui({}, *proposing(policy_at(TESTED, metadata=claims), policy_at(TESTED, metadata=claims)),
                 call("propose_request", request=policy_at(RETRAINED, metadata=claims)), say("Approve it to run."))

    first = message(base, "Test my policy.")["proposal"]
    assert fix_in_text(first) is None and first["fix_of"] is None
    wait_for_run(base, approve(base, first))  # nothing to confirm
    same = message(base, "Again.")["proposal"]
    assert fix_in_text(same) is None
    wait_for_run(base, approve(base, same))
    changed = message(base, "I retrained it.")["proposal"]
    assert fix_in_text(changed) == {"run": "R2", "old": {"path": str(TESTED), "sha256": OLD_HASH},
                                    "new": {"path": str(RETRAINED), "sha256": NEW_HASH}}
    assert sent_approval(base, changed)[0] == 400  # whatever the agent wrote, only the user confirms


def test_the_same_file_under_another_spelling_of_its_path_is_not_a_changed_model(ui):
    respelled = TESTED.parent / ".." / "models" / TESTED.name
    base, _ = ui({}, *proposing(policy_at(TESTED), policy_at(respelled)))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))

    assert fix_in_text(message(base, "Again.")["proposal"]) is None


OUT_OF_DATE = {"error": (
    "This proposal is out of date: since it was made, another run was approved or its model file changed, so it does "
    "not say rightly which run it is a fix of. Nothing ran; ask the agent to propose it again.")}


def test_a_changed_model_proposed_before_the_first_approval_cannot_be_approved_after_it(ui):
    """The user approves P1 while the agent, already answering, has proposed another version but not shown it yet."""
    proposed, go_on = threading.Event(), threading.Event()

    def still_writing(messages):
        proposed.set()
        assert go_on.wait(20)
        return say("Here is your other one.")

    base, _ = ui({}, call("propose_request", request=policy_at(TESTED)), say("Approve it to run."),
                 call("propose_request", request=policy_at(RETRAINED)), still_writing, say("Explained."))
    first = message(base, "Test my policy.")["proposal"]
    turns = []
    asking = threading.Thread(target=lambda: turns.append(message(base, "And my retrained one.")))
    asking.start()
    assert proposed.wait(20)
    run_id = approve(base, first)
    go_on.set()
    asking.join(20)
    wait_for_run(base, run_id)
    late = turns[0]["proposal"]
    assert fix_in_text(late) is None  # there was no run yet that it could be a fix of

    assert sent_approval(base, late) == (400, OUT_OF_DATE)
    assert sent_approval(base, late, confirm_fix=True) == (400, OUT_OF_DATE)  # the text names no earlier run
    assert run_ids(base) == ["R1"]


def test_a_model_file_that_changed_while_its_proposal_waited_does_not_run_as_the_version_shown(ui, tmp_path):
    model = tmp_path / "policy.npz"
    shutil.copy(TESTED, model)
    base, _ = ui({}, *proposing(policy_at(model)), call("propose_request", request=policy_at(model)),
                 say("Approve it to run."), call("propose_request", request=policy_at(model)), say("Approve it to run."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    waiting = message(base, "Again.")["proposal"]
    assert fix_in_text(waiting) is None
    shutil.copy(RETRAINED, model)

    assert sent_approval(base, waiting) == (400, OUT_OF_DATE)
    assert run_ids(base) == ["R1"]
    again = message(base, "Propose it again.")["proposal"]
    assert fix_in_text(again)["new"] == {"path": str(model), "sha256": NEW_HASH}

    model.unlink()  # and one that is gone can't be read at all
    assert sent_approval(base, again, confirm_fix=True) == (400, OUT_OF_DATE)


def test_after_new_run_no_model_is_a_fix_of_one_from_the_conversation_before(ui):
    base, _ = ui({}, *proposing(policy_at(TESTED), policy_at(RETRAINED)))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    asked = http("POST", base + "/api/new-run", {})[1]["asked"]
    assert http("POST", base + "/api/new-run", {"confirm": True, "asked": asked})[0] == 200

    proposal = message(base, "Test this other model.")["proposal"]

    assert fix_in_text(proposal) is None
    assert sent_approval(base, proposal) == (200, {"run": "R2"})
    wait_for_run(base, "R2")


# --- hashing a large model file takes time: nothing else waits for it -------------------------------------------------

@contextmanager
def approving(base, proposal, model, **confirmation):
    """The user's approval of `proposal`, held while the testbed reads its `model` file: the file is a pipe until the
    testbed has opened it. Yields the answers list, which has the approval's once the block has ended."""
    kept, answers = shutil.copy(model, model.with_name("kept.npz")), []
    model.unlink()
    os.mkfifo(model)
    click = threading.Thread(target=lambda: answers.append(sent_approval(base, proposal, **confirmation)))
    click.start()
    deadline, pipe = time.time() + 20, None
    while pipe is None:
        try:
            pipe = os.open(model, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:  # the testbed has not opened it yet
            assert time.time() < deadline, "the approval never read the model file"
            time.sleep(0.01)
    os.set_blocking(pipe, True)
    os.replace(kept, model)  # the next one who opens it reads the file itself
    try:
        yield answers
    finally:
        with os.fdopen(pipe, "wb") as end:
            end.write(model.read_bytes())
        click.join(30)


def waiting_proposal(ui, tmp_path):
    model = tmp_path / "policy.npz"
    shutil.copy(TESTED, model)
    base, _ = ui({}, *proposing(policy_at(model)))
    return base, message(base, "Test my policy.")["proposal"], model


def test_the_page_gets_its_answers_while_an_approval_reads_a_large_model_file(ui, tmp_path):
    base, proposal, model = waiting_proposal(ui, tmp_path)

    with approving(base, proposal, model) as answers:
        status, state = http("GET", base + "/api/state", timeout=5)
        assert (status, state["proposal"]["id"], state["runs"]) == (200, "P1", [])

    assert answers == [(200, {"run": "R1"})]
    assert wait_for_run(base, "R1")["report"]["sha256"] == OLD_HASH


def test_a_second_approval_while_the_first_reads_the_model_file_starts_no_second_run(ui, tmp_path):
    base, proposal, model = waiting_proposal(ui, tmp_path)

    with approving(base, proposal, model) as answers:
        second = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]}, timeout=5)

    assert second == (200, {"run": "R1"})
    assert answers == [(400, {"error": "there is no proposal to approve"})]
    assert run_ids(base) == ["R1"]


def test_new_run_while_an_approval_reads_the_model_file_ends_the_conversation_and_nothing_runs(ui, tmp_path):
    base, proposal, model = waiting_proposal(ui, tmp_path)

    with approving(base, proposal, model) as answers:
        asked = http("POST", base + "/api/new-run", {}, timeout=5)[1]["asked"]
        assert http("POST", base + "/api/new-run", {"confirm": True, "asked": asked}, timeout=5)[0] == 200

    assert answers == [(410, {"error": "this page is on a conversation that has ended. Reload the page to go on in the "
                                       "new one."})]
    assert run_ids(base) == []


def test_a_newer_proposal_made_while_an_approval_reads_the_model_file_is_the_only_one_to_approve(ui, tmp_path):
    model = tmp_path / "policy.npz"
    shutil.copy(TESTED, model)
    base, _ = ui({}, call("propose_request", request=policy_at(model)), say("Approve it to run."),
                 call("propose_request", request=policy_at(model)), say("Approve this one."))
    proposal = message(base, "Test my policy.")["proposal"]

    with approving(base, proposal, model) as answers:
        newer = message(base, "Change it.")["proposal"]

    assert answers == [(400, {"error": "a newer proposal replaced this one; approve the request shown now"})]
    assert run_ids(base) == [] and newer["id"] == "P2"


def test_twelve_approvals_at_once_start_one_run(ui, tmp_path):
    base, proposal, _ = waiting_proposal(ui, tmp_path)
    answers = []
    clicks = [threading.Thread(target=lambda: answers.append(sent_approval(base, proposal)[0])) for _ in range(12)]
    for click in clicks:
        click.start()
    for click in clicks:
        click.join(30)

    assert sorted(answers) == [200] + [400] * 11
    assert run_ids(base) == ["R1"]


# --- a model on a remote machine, which only its job hashes ---------------------------------------------------------

def on_lab_gpu(tmp_path, path):
    """A test request for the control policy in the file at `path` on lab-gpu."""
    return remote_request(remote_model(tmp_path / "out", path=path), scenarios=["sensor-offset"],
                          metadata={"reasons": {"sensor-offset": "a check"}})


def model_on_lab_gpu(tmp_path):
    """A model in a folder of its own on lab-gpu, and the machines, whose read-only tools may look in that folder."""
    model = tmp_path / "models" / "policy.npz"
    model.parent.mkdir()
    shutil.copy(TESTED, model)
    return model, registry(tmp_path, scheduler="none", folders=[str(model.parent)])


def test_a_remote_file_known_to_have_changed_needs_the_confirmation_while_its_new_hash_is_not_known(ui, tmp_path):
    model, machines = model_on_lab_gpu(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run, run))
    wait_for_run(base, approve(base, message(base, "Test my cluster model.")["proposal"]), timeout=90)
    shutil.copy(RETRAINED, model)

    proposal = message(base, "I retrained it. Test it again.")["proposal"]

    assert fix_in_text(proposal) == {"run": "R1", "old": {"path": str(model), "sha256": OLD_HASH},
                                     "new": {"path": str(model), "sha256": None}}
    assert sent_approval(base, proposal)[0] == 400 and run_ids(base) == ["R1"]
    assert sent_approval(base, proposal, confirm_fix=True) == (200, {"run": "R2"})
    wait_for_run(base, "R2", timeout=90)
    assert [run["model"]["sha256"] for run in conversation(base)["runs"]] == [OLD_HASH, NEW_HASH]


def forget_hashes(remote):
    (remote.home / ".cache" / "robot-testbed" / "model-hashes.json").unlink()


def test_a_remote_model_whose_hash_is_no_longer_known_needs_the_confirmation_only_if_its_file_looks_changed(
        ui, remote, tmp_path):
    model, machines = model_on_lab_gpu(tmp_path)
    run = on_lab_gpu(tmp_path, model)
    base, _ = ui(machines, *proposing(run), call("propose_request", request=run), say("Approve it to run."),
                 call("propose_request", request=run), say("Approve it to run."))
    wait_for_run(base, approve(base, message(base, "Test my cluster model.")["proposal"]), timeout=90)
    forget_hashes(remote)

    same = message(base, "Again.")["proposal"]
    os.utime(model, ns=(model.stat().st_atime_ns, model.stat().st_mtime_ns + 10**9))  # written again since
    rewritten = message(base, "Again.")["proposal"]

    assert fix_in_text(same) is None
    assert fix_in_text(rewritten) == {"run": "R1", "old": {"path": str(model), "sha256": OLD_HASH},
                                      "new": {"path": str(model), "sha256": None}}


def test_a_remote_link_that_leads_to_another_file_now_is_a_new_path(ui, tmp_path):
    model, machines = model_on_lab_gpu(tmp_path)
    shutil.copy(RETRAINED, model.with_name("fixed.npz"))
    latest = model.with_name("latest.npz")
    latest.symlink_to(model)
    run = on_lab_gpu(tmp_path, latest)
    base, _ = ui(machines, *proposing(run), call("propose_request", request=run), say("Approve it to run."))
    wait_for_run(base, approve(base, message(base, "Test my latest model.")["proposal"]), timeout=90)
    latest.unlink()
    latest.symlink_to(model.with_name("fixed.npz"))

    proposal = message(base, "Again.")["proposal"]

    assert fix_in_text(proposal) == {"run": "R1", "old": {"path": str(model.resolve()), "sha256": OLD_HASH},
                                     "new": {"path": str(model.resolve().with_name("fixed.npz")), "sha256": None}}


def test_a_remote_model_that_could_not_be_looked_at_before_its_first_run_is_the_same_one_after_it(ui, tmp_path):
    """The first proposal is outside the user's folders, so the testbed doesn't look; approving it adds the folder."""
    model, _ = model_on_lab_gpu(tmp_path)
    link = tmp_path / "scratch"
    link.symlink_to(model.parent)
    run = on_lab_gpu(tmp_path, link / model.name)
    base, _ = ui(registry(tmp_path, scheduler="none"), *proposing(run), call("propose_request", request=run),
                 say("Approve it to run."))
    first = message(base, "Test my cluster model.")["proposal"]
    assert "not checked" in json.loads(first["text"])["metadata"]["model_identity"]["error"]
    wait_for_run(base, approve(base, first), timeout=90)

    again = message(base, "Again.")["proposal"]

    assert json.loads(again["text"])["metadata"]["model_identity"]["sha256"] == OLD_HASH
    assert fix_in_text(again) is None


def test_a_fix_proposed_while_the_run_it_names_was_going_can_be_approved_once_that_runs_hash_is_known(
        ui, tmp_path, monkeypatch):
    model, machines = model_on_lab_gpu(tmp_path)
    fixed = model.with_name("fixed.npz")
    shutil.copy(RETRAINED, fixed)
    go_on = threading.Event()

    def run_request(*args, **kwargs):
        go_on.wait(20)
        return testbed.run_request(*args, **kwargs)

    monkeypatch.setattr(agent, "run_request", run_request)
    base, _ = ui(machines, call("propose_request", request=on_lab_gpu(tmp_path, model)), say("Approve it to run."),
                 call("propose_request", request=on_lab_gpu(tmp_path, fixed)), say("Approve it next."),
                 say("Explained."), say("Explained."))
    run_id = approve(base, message(base, "Test my cluster model.")["proposal"])
    proposal = message(base, "And then the fixed one.")["proposal"]
    go_on.set()
    wait_for_run(base, run_id, timeout=90)

    assert fix_in_text(proposal)["old"] == {"path": str(model), "sha256": None}
    assert conversation(base)["runs"][0]["model"]["sha256"] == OLD_HASH
    assert sent_approval(base, proposal)[0] == 400 and run_ids(base) == ["R1"]
    assert sent_approval(base, proposal, confirm_fix=True) == (200, {"run": "R2"})
    wait_for_run(base, "R2", timeout=90)
