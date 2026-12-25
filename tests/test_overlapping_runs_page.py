"""The right pane when a proposal arrives during a run, when two runs overlap, and when the testbed doesn't answer for
a moment, in headless Google Chrome. Skipped without Playwright or Google Chrome.
"""
import json

from test_chat_agent import call, say
from test_chat_agent import request as local_request
from test_chat_ui import http
from test_new_run_in_chrome import button, goes
from test_page_in_chrome import (  # noqa: F401  (chrome and page: fixtures)
    REPORTED_RUN, approved_in_page, asked, chrome, local_app, notes, opened, page, second_scenario_runs, served, until)
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)

BOTH_READY = "The second one is ready."


def two_proposals(tmp_path, first="Explained-1.", second="Explained-2."):
    """local_app, whose agent also proposes the same model with sensor-offset (P2) at the user's second message."""
    app, release = local_app(tmp_path)
    model = json.loads(json.dumps(app.session.llm.script[0]["content"][0]["input"]["request"]["model"]))
    again = local_request(model=model, scenarios=["sensor-offset"], metadata={"reasons": {"sensor-offset": "a check"}})
    app.session.llm.script[-1:] = [call("propose_request", request=again), say(BOTH_READY), say(first), say(second)]
    return app, release


def second_proposed(page, base, tmp_path):
    """R1 runs (held in its second scenario) and P2 has arrived."""
    approved_in_page(page, base)
    until(lambda: second_scenario_runs(tmp_path))
    asked(page, "And with a sensor offset.")
    page.get_by_text(BOTH_READY).wait_for()


def headings(page):
    return page.locator("#panel .card > h3").all_inner_texts()


def polled(page, run_id="R1", times=2):
    """Wait until the page has asked for the run again, and drawn it."""
    for _ in range(times + 1):
        with page.expect_response(lambda r: r.url.endswith(f"/api/runs/{run_id}")):
            pass


def test_a_proposal_that_arrives_during_a_run_stays_above_its_cards_as_the_user_left_it(page, tmp_path):
    app, release = two_proposals(tmp_path)
    with served(app) as base:
        second_proposed(page, base, tmp_path)
        card = page.locator("#panel .card", has=page.get_by_role("heading", name="Proposed test request P2"))
        polled(page)
        assert headings(page) == ["Proposed test request P2", "Run R1"]

        folded = card.get_by_text("The exact request that will run", exact=True)
        folded.click()
        card.get_by_role("button", name="Approve and run").focus()
        polled(page)
        during = page.evaluate("() => document.activeElement.textContent"), card.locator("details[open]").count()
        release.write_text("")
        page.get_by_text("Explained-1.").wait_for(timeout=60000)

        assert during == ("Approve and run", 1)
        assert headings(page)[:2] == ["Proposed test request P2", "Run R1"] and headings(page)[-1] == "Report"
        assert card.locator("details[open]").count() == 1
        assert page.evaluate("() => document.activeElement.textContent") == "Approve and run"
        page.keyboard.press("Enter")
        page.get_by_text("Run R2 started.").wait_for(timeout=10000)
        page.get_by_text("Explained-2.").wait_for(timeout=60000)
        assert headings(page)[0] == "Run R2" and headings(page)[-1] == "Report"


def test_a_ticked_fix_confirmation_stays_ticked_while_a_run_goes(ui, remote, page):
    base, _, _ = ui([machine()])
    page.route("**/api/runs/R9", lambda route: route.fulfill(json=dict(REPORTED_RUN, state="running", report=None)))
    opened(page, base)
    version = {"path": "/models/a.npz", "sha256": "ab" * 32}
    proposal = {"id": "P2", "text": "{}", "digest": "d", "code": "123456", "would_run": ["sensor-noise"], "skipped": {},
                "warnings": [], "reasons": {}, "fix_of": {"run": "R9", "old": version, "new": version},
                "summary": {"model_type": "control-policy", "test_level": "simulation", "model": "a", "runtime": "local"}}

    page.evaluate("(p) => { follow('R9', { would_run: [], reasons: {} }); proposalReady(p); }", proposal)
    box = page.get_by_label("I confirm that this is a fix of the model tested in R9")
    box.check()
    polled(page, "R9")

    assert box.is_checked() and page.get_by_role("button", name="Approve and run").is_enabled()
    assert headings(page) == ["Proposed test request P2", "Run R9"]


def test_each_of_two_overlapping_runs_shows_its_own_progress_report_links_and_explanation(page, tmp_path):
    app, release = two_proposals(tmp_path)
    with served(app) as base:
        second_proposed(page, base, tmp_path)
        page.get_by_role("button", name="Approve and run").click()
        page.get_by_text("Run R2 started.").wait_for(timeout=10000)
        seen = set()
        for _ in range(30):  # the pane doesn't go back and forth between the two
            seen.add(tuple(headings(page)))
            page.wait_for_timeout(50)
        progress = page.inner_text("#panel")
        page.evaluate("""() => { window.wentOn = []; const button = document.querySelector("#new-run");
          new MutationObserver(() => { if (!button.disabled) window.wentOn.push(document.querySelector("#messages").innerText); })
            .observe(button, { attributes: true, attributeFilter: ["disabled"] }); }""")
        assert button(page).is_disabled()

        release.write_text("")
        for explanation in ("Explained-1.", "Explained-2."):
            page.get_by_text(explanation, exact=True).wait_for(timeout=60000)
        goes(page, "on")
        went_on = page.evaluate("() => window.wentOn")

        assert seen == {("Run R2",)} and "sensor-offset" in progress and "sensor-noise" not in progress
        assert "Explained-1." in went_on[0] and "Explained-2." in went_on[0]  # not before both are shown
        assert notes(page, "R1", "ended") == ["Run R1 has ended. Show run R1"]
        assert notes(page, "R2", "ended") == ["Run R2 has ended. Its results are on the right."]
        for run_id, scenario, other in (("R2", "sensor-offset", "sensor-noise"), ("R1", "sensor-noise", "sensor-offset"),
                                        ("R2", "sensor-offset", "sensor-noise")):
            if page.locator("#panel h3").first.inner_text() != f"Run {run_id}":
                page.get_by_role("button", name=f"Show run {run_id}").last.click()
            assert headings(page) == [f"Run {run_id}", "Each scenario, replayed from its step log", "Report"]
            rows = page.locator("#panel tbody tr td:first-child").all_inner_texts()
            links = {link.get_attribute("href").split("/")[2] for link in page.locator("#panel a").all()}
            steps = page.locator("#panel .steps").inner_text()
            assert rows == ["baseline", scenario] and links == {run_id}
            assert scenario in steps and other not in steps


def test_an_earlier_run_can_still_be_shown_and_cancelled_while_the_later_one_goes(page, tmp_path):
    app, release = two_proposals(tmp_path)
    page.on("dialog", lambda dialog: dialog.accept())
    try:
        with served(app) as base:
            second_proposed(page, base, tmp_path)
            page.get_by_role("button", name="Approve and run").click()
            page.get_by_text("Run R2 started.").wait_for(timeout=10000)

            page.get_by_role("button", name="Show run R1").click()
            assert headings(page) == ["Run R1"]
            page.get_by_role("button", name="Cancel run").click()

            page.get_by_text("Run R1 has ended: you cancelled it.").wait_for(timeout=60000)
            states = {run["id"]: run["state"] for run in http("GET", base + "/api/state")[1]["runs"]}
            assert states["R1"] != "running" and states["R2"] == "running"
            page.get_by_role("button", name="Show run R2").click()  # and back
            assert headings(page) == ["Run R2"]
    finally:
        release.write_text("")


def stubbed(page, **runs):
    """The page is told that these runs are as given (a dict the test may change)."""
    page.route("**/api/runs/*", lambda route: route.fulfill(json=runs[route.request.url.split("/")[-1]]))


def test_an_earlier_run_that_fails_says_why_in_the_chat(ui, remote, page):
    base, _, _ = ui([machine()])
    first = {"id": "R8", "state": "running", "cancelling": False, "events": [], "report": None, "fix": None, "error": None}
    stubbed(page, R8=first, R9=dict(first, id="R9"))
    opened(page, base)
    page.evaluate("() => { for (const id of ['R8', 'R9']) follow(id, { would_run: [], reasons: {} }); }")

    first.update(state="error", error="the runtime <b>stopped</b>")

    page.get_by_text("Run R8 has ended: it failed (the runtime <b>stopped</b>).").wait_for(timeout=10000)
    page.wait_for_timeout(1200)
    assert "failed" not in page.inner_text("#panel") and "Run R9" in page.inner_text("#panel")


def test_a_fix_suggested_while_a_proposal_waits_takes_its_place_in_the_pane_and_an_older_one_does_not(ui, remote, page):
    """Only the newest proposal can be approved."""
    base, _, _ = ui([machine()])
    run = {"id": "R8", "state": "running", "cancelling": False, "events": [], "report": None, "error": None,
           "explanation": "Explained.", "left_out": []}
    proposal = {"text": "{}", "digest": "d", "code": "123456", "would_run": [], "skipped": {}, "warnings": [],
                "reasons": {}, "summary": {"model_type": "a", "test_level": "b", "model": "c", "runtime": "local"}}
    for waiting, fix, shown in (("P9", "P10", "P10"), ("P12", "P11", "P12")):
        now = dict(run)
        stubbed(page, R8=now)
        opened(page, base)
        page.evaluate("(p) => { follow('R8', { would_run: [], reasons: {} }); proposalReady(p); }", dict(proposal, id=waiting))
        now.update(state="done", fix=dict(proposal, id=fix))
        page.get_by_role("button", name=f"Show proposal {fix}").wait_for(timeout=10000)

        assert headings(page) == [f"Proposed test request {shown}", "Run R8"]


def test_a_fetched_file_is_linked_in_the_folder_of_its_own_run(ui, remote, page):
    base, _, _ = ui([machine()])
    fetch = {"id": "C1", "machine": "lab-gpu", "fetch": True, "state": "waiting", "code": "123456", "digest": "d",
             "command": "cat", "line": "cat", "time_limit": 3600, "reason": "to copy it", "warning": None}
    ran = dict(fetch, state="ran", result={"saved_to": "fetched/recording.bin", "size": 5})
    page.route("**/api/runs/R9/fetch", lambda route: route.fulfill(json={"command": fetch}))
    page.route("**/api/commands/run", lambda route: route.fulfill(json={"command": ran, "tools": [], "commands": []}))
    stubbed(page, R9=REPORTED_RUN, R8=dict(REPORTED_RUN, id="R8", state="running", report=None))
    opened(page, base)
    page.evaluate("""() => { document.querySelector("main").classList.remove("chat-only");
      follow("R9", { would_run: [], reasons: {} }); }""")
    page.get_by_text("Files left on lab-gpu", exact=False).click()
    page.get_by_role("button", name="Fetch", exact=True).click()
    page.evaluate("() => { follow('R8', { would_run: [], reasons: {} }); }")
    polled(page, "R8")

    page.get_by_role("button", name="Run once").click()

    assert page.get_by_role("link", name="fetched/recording.bin").get_attribute("href") == "/runs/R9/fetched/recording.bin"


# --- a run's card keeps the keyboard, and a poll that fails doesn't end the page's look at the run -------------------

def test_cancel_run_keeps_the_keyboard_while_the_run_is_drawn_anew(page, tmp_path):
    app, release = local_app(tmp_path)
    try:
        with served(app) as base:
            approved_in_page(page, base)
            until(lambda: second_scenario_runs(tmp_path))
            cancel = page.get_by_role("button", name="Cancel run")
            cancel.focus()

            polled(page)
            assert page.evaluate("() => document.activeElement.textContent") == "Cancel run"
            questions = []
            page.on("dialog", lambda dialog: (questions.append(dialog.message), dialog.accept()))
            page.keyboard.press("Enter")

            page.get_by_text("Run R1 has ended: you cancelled it.").wait_for(timeout=60000)
            assert len(questions) == 1 and questions[0].startswith("Cancel run R1?")
    finally:
        release.write_text("")


def test_after_failed_requests_the_page_asks_again_and_shows_the_runs_end(page, tmp_path):
    app, release = local_app(tmp_path)
    asks = []

    def unreliable(route):
        asks.append(route.request.url)
        if len(asks) == 2:
            route.abort()
        elif len(asks) == 3:
            route.fulfill(status=502, content_type="text/html", body="<p>Bad gateway</p>")
        else:
            route.continue_()

    page.route("**/api/runs/R1", unreliable)
    with served(app) as base:
        approved_in_page(page, base)
        until(lambda: page.wait_for_timeout(50) or len(asks) > 3, timeout=10)
        assert button(page).is_disabled()  # the run is still to come
        release.write_text("")

        page.get_by_text("Explained.", exact=True).wait_for(timeout=60000)
        assert notes(page, "R1", "ended") == ["Run R1 has ended. Its results are on the right."]
        assert "Full report (Markdown)" in page.inner_text("#panel")
        goes(page, "on")


def test_the_page_stops_asking_for_a_run_the_testbed_no_longer_has_and_says_so(ui, remote, page):
    base, _, _ = ui([machine()])
    run = {"id": "R9", "state": "running", "cancelling": False, "report": None,
           "events": [{"kind": "started", "scenarios": ["baseline"], "runtime": "local", "environment": "mock_sim"}]}
    for status, error in ((404, "no such run"), (410, "this page is on a conversation that has ended")):
        asks, over = [], []

        def answer(route):
            asks.append(1)
            route.fulfill(status=status, json={"error": error}) if over else route.fulfill(json=run)

        page.unroute("**/api/runs/R9")
        page.route("**/api/runs/R9", answer)
        opened(page, base)
        page.evaluate("() => { follow('R9', { would_run: [], reasons: {} }); }")
        page.locator("button.cancel").wait_for(state="attached")  # the pane is closed: no proposal opened it
        over.append(True)

        page.get_by_text(f"The testbed gives no more news of run R9: {error}").first.wait_for(timeout=10000)
        asked_by_then = len(asks)
        page.wait_for_timeout(1500)
        assert len(asks) == asked_by_then
        pane = page.locator("#panel").text_content()
        assert "Running" not in pane and "Cancel run" not in pane and "no more news of run R9" in pane


def test_a_run_whose_end_the_page_already_has_is_shown_whole_though_the_conversation_ends_meanwhile(ui, remote, page):
    base, _, _ = ui([machine()])
    ended = dict(REPORTED_RUN, events=[{"kind": "scenario", "vulnerability": "baseline", "outcome": "pass"}])
    for state, says in (("done", "The arm is unsafe."), ("explaining", "The testbed gives no more news of run R9")):
        asks = []

        def answer(route):  # it answers once: the page is then still replaying the run
            asks.append(1)
            route.fulfill(status=404, json={"error": "no such run"}) if asks[1:] else route.fulfill(json=dict(ended, state=state))

        page.unroute("**/api/runs/R9")
        page.route("**/api/runs/R9", answer)
        opened(page, base)
        page.evaluate("() => { follow('R9', { would_run: [], reasons: {} }); }")

        page.locator("#messages").get_by_text(says).wait_for(timeout=10000)
        page.locator("#panel h3", has_text="Report").wait_for(state="attached", timeout=10000)


def test_a_finished_run_is_explained_and_new_run_works_again_though_the_testbed_stops_answering_meanwhile(
        page, tmp_path):
    app, release = local_app(tmp_path)
    down, refused = [], []

    def testbed(route):  # it answers nothing more from the moment the page has the finished run, until `down` is empty
        if down:
            refused.append(route.request.url)
            return route.abort()
        answer = route.fetch()
        route.fulfill(response=answer)
        if route.request.url.endswith("/api/runs/R1") and answer.json()["state"] == "done":
            down.append(True)

    with served(app) as base:
        approved_in_page(page, base)
        until(lambda: second_scenario_runs(tmp_path))
        page.route("**/api/**", testbed)
        release.write_text("")

        page.get_by_text("Explained.", exact=True).wait_for(timeout=30000)
        assert "Full report (Markdown)" in page.inner_text("#panel")
        goes(page, "on")
        assert down and [url for url in refused if url.endswith("/api/runs/R1")] == []  # it has all of the run

        down.clear()
        page.on("dialog", lambda dialog: dialog.accept())
        button(page).click()
        page.get_by_text("Phase: Setup", exact=True).wait_for(timeout=15000)
        assert "Explained." not in page.inner_text("#messages")


def test_a_command_or_form_the_agent_replaced_during_the_replay_is_not_shown_with_the_explanation(ui, remote, page):
    """Only the newest command can run, and only the newest form can be answered."""
    base, _, _ = ui([machine()])
    command = {"machine": "lab-gpu", "fetch": None, "state": "waiting", "code": "123456", "digest": "d", "command": "ls",
               "line": "ls", "time_limit": 120, "reason": "to look", "warning": None}
    form = {"model": "arm", "model_type": "control-policy", "test_level": "simulation", "fields": [], "saved": {}}
    stubbed(page, R9=dict(REPORTED_RUN, commands=[dict(command, id="C9")], form=dict(form, id="F9"),
                          events=[{"kind": "scenario", "vulnerability": "baseline", "outcome": "pass"}]))
    opened(page, base)
    page.evaluate("() => { follow('R9', { would_run: [], reasons: {} }); }")
    page.get_by_text("Run R9 has ended.").wait_for(timeout=10000)
    assert "The arm is unsafe." not in page.inner_text("#messages")  # the page is replaying the run

    page.evaluate("([c, f]) => { showForm(f); showCommands([c]); }", [dict(command, id="C10"), dict(form, id="F10")])
    page.get_by_text("The arm is unsafe.").wait_for(timeout=10000)
    page.wait_for_timeout(200)

    chat = page.inner_text("#messages")
    assert "Command approval C10" in chat and "Command approval C9" not in chat
    assert "Run interview F10" in chat and "Run interview F9" not in chat
    assert page.get_by_role("button", name="Run once").count() == 1
