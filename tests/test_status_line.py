"""Ticket 65: one line above the chat shows where the user is (the phase, the machine, the model with its short hash,
and the run), as the testbed works it out (ticket 64).

The page is read in headless Google Chrome, with the scripted LLM and the fake remote machine of the other page tests.
"""
import hashlib

from test_chat_agent import call, say
from test_chat_agent import request as local_request
from test_page_in_chrome import (  # noqa: F401  (chrome and page: fixtures)
    approved_in_page, asked, chrome, local_app, opened, page, served, sync_api, until)
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import interview, ui  # noqa: F401  (ui: a fixture: (base URL, the app))


def shows(page, text):
    """Wait until the status line reads exactly `text`, in sight."""
    line = page.locator("#status-line")
    sync_api.expect(line).to_have_text(text, timeout=15000)
    assert line.is_visible()


def test_a_new_conversation_shows_only_its_phase_in_one_line_above_the_chat(ui, page):
    base, _ = ui({})
    opened(page, base)

    shows(page, "Phase: Setup")
    line, chat = page.locator("#status-line").bounding_box(), page.locator("#messages").bounding_box()
    assert line["y"] + line["height"] <= chat["y"]


def test_a_machine_the_agent_looked_at_shows_after_that_turn(ui, remote, page, tmp_path):
    base, _ = ui(registry(tmp_path), call("survey_remote_machine", machine="lab-gpu"), say("It has no GPU."))
    opened(page, base)

    asked(page, "What does lab-gpu have?")

    shows(page, "Phase: Model selection · Machine: lab-gpu")


def test_the_model_shows_by_its_name_from_the_interview_on_and_by_its_file_name_otherwise_without_an_unknown_hash(
        ui, remote, page, tmp_path):
    base, _ = ui(registry(tmp_path), interview(), say("Fill in the form."),
                 call("propose_request", request=local_request()), say("Approve it to run."))
    opened(page, base)

    asked(page, "Run the testbed on arm-policy.")
    shows(page, "Phase: Running · Model: arm-policy")  # its machine and hash are not known yet: left out
    asked(page, "Test my own policy instead.")
    shows(page, "Phase: Running · Machine: this computer · Model: bc_policy.npz")


def test_a_model_folder_shows_by_its_own_name(ui, remote, page, tmp_path):
    folder = tmp_path / "pi0-arm"
    folder.mkdir()
    proposal = remote_request(remote_model(tmp_path / "out", path=f"{folder}/"),
                              metadata={"reasons": {"sensor-offset": "a check", "stuck-joint": "a check"}})
    base, _ = ui(registry(tmp_path, scheduler="none"), call("propose_request", request=proposal),
                 say("Approve it to run."))
    opened(page, base)

    asked(page, "Test the policy in that folder.")

    shows(page, "Phase: Running · Machine: lab-gpu · Model: pi0-arm")


def test_a_stand_in_model_says_that_it_has_no_hash(ui, page):
    base, _ = ui({}, call("propose_request", request=local_request(model="obeying-stand-in")), say("Approve it to run."))
    opened(page, base)

    asked(page, "Test the stand-in.")

    shows(page, "Phase: Running · Machine: this computer · Model: obeying-stand-in (no hash)")


def test_a_run_shows_from_its_approval_on_and_its_model_hash_once_the_report_has_it(page, tmp_path):
    app, release = local_app(tmp_path)  # its model is held_model.py, and the run is held until `release` is written
    with served(app) as base:
        approved_in_page(page, base)
        shows(page, "Phase: Running · Machine: this computer · Model: held_model.py · Run: R1")

        release.write_text("")

        sha256 = hashlib.sha256((tmp_path / "held_model.py").read_bytes()).hexdigest()
        shows(page, f"Phase: Debugging · Machine: this computer · Model: held_model.py (hash {sha256[:8]}) · Run: R1")


def test_after_a_reload_the_line_shows_the_same_and_still_follows_a_run_that_is_going(page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        approved_in_page(page, base)
        going = "Phase: Running · Machine: this computer · Model: held_model.py · Run: R1"
        shows(page, going)
        page.reload()
        shows(page, going)

        release.write_text("")

        sha256 = hashlib.sha256((tmp_path / "held_model.py").read_bytes()).hexdigest()
        ended = f"Phase: Debugging · Machine: this computer · Model: held_model.py (hash {sha256[:8]}) · Run: R1"
        shows(page, ended)
        page.reload()
        shows(page, ended)


def test_a_look_that_fails_while_a_run_goes_does_not_leave_the_line_behind(page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        approved_in_page(page, base)
        shows(page, "Phase: Running · Machine: this computer · Model: held_model.py · Run: R1")
        failed = []
        page.route("**/api/state", lambda route: (failed.append(route.request.url), route.abort()))
        until(lambda: page.wait_for_timeout(100) or failed)
        page.unroute("**/api/state")

        release.write_text("")

        sha256 = hashlib.sha256((tmp_path / "held_model.py").read_bytes()).hexdigest()
        shows(page, f"Phase: Debugging · Machine: this computer · Model: held_model.py (hash {sha256[:8]}) · Run: R1")


def test_a_model_name_is_drawn_as_text_and_a_long_one_leaves_the_rest_of_the_line_in_sight(ui, page):
    name = "<b>arm</b>" + "-policy" * 60
    where = {"phase": "debugging", "machine": "lab-gpu", "runs": [{"id": "R2", "state": "done"}],
             "model": {"name": name, "type": "control-policy", "path": "/data/arm.npz",
                       "sha256": "c0ffee00" * 8, "has_hash": True}}
    base, _ = ui({})
    page.route("**/api/state", lambda route: route.fulfill(json=dict(route.fetch().json(), conversation=where)))
    opened(page, base)

    shows(page, f"Phase: Debugging · Machine: lab-gpu · Model: {name} (hash c0ffee00) · Run: R2")
    line = page.locator("#status-line")
    end = line.evaluate("""(line) => { const last = document.createRange(), text = line.lastChild;
      last.setStart(text, text.length - "Run: R2".length); last.setEnd(text, text.length);
      return { right: last.getBoundingClientRect().right, height: line.offsetHeight }; }""")
    assert end["right"] <= 1100  # the page is 1280 wide: the hash and the run are in sight, and the right end is free
    assert end["height"] < 30  # one line
