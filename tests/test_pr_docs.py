"""The pr-docs check (ticket 51): every pull request documents itself.

Each test runs scripts/check_pr_docs.py as CI does: a pull request event file and a git repository with real
commits. It checks whether the check passes and what it prints.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_pr_docs.py"
TICKETS = ".scratch/robot-ml-testbed/issues"
CI_TICKET = f"{TICKETS}/51-ci-tests.md"
REPO = "shay7210/robot-ml-testbed"
ISSUE_URL = f"https://github.com/{REPO}/issues"

BASE_FILES = {
    "README.md": "# Testbed\n",
    "GLOSSARY.md": "# Glossary\n\n**Plan**:\nSteps proposed by a planner.\n",
    "docs/adr/0001-planners-propose.md": "# Planners propose\n",
    "testbed/runner.py": "RUNS = 1\n",
    "testbed/request.py": "REQUEST = 1\n",
    "tests/test_runner.py": "def test_a_run_finishes():\n    assert True\n",
    CI_TICKET: f"# 51: CI\n\n**GitHub:** {ISSUE_URL}/27\n\n- [x] Tests run.\n- [ ] Docs are checked.\n- [ ] Merged.\n",
}

DESCRIPTION = """\
## Summary

```text
run
└── finish
```

`testbed/runner.py` counts runs twice.

## Evidence

- **Before:** `test_a_run_finishes` fails.
- **After:** `test_a_run_finishes` passes.

## Merge Danger

**Door:** two-way

**Blast Radius:** runner

## Records

- **Ticket:** Refs #27, `.scratch/robot-ml-testbed/issues/51-ci-tests.md`
- **New terms:** none
- **New decision:** none
- **Docs:** none, because nothing a user sees changes
"""

# What the pull request of DESCRIPTION changes: code, its test, and one ticked box.
CHANGE = {
    "testbed/runner.py": "RUNS = 2\n",
    "tests/test_runner.py": "def test_a_run_finishes():\n    assert 2\n",
    CI_TICKET: BASE_FILES[CI_TICKET].replace("- [ ] Docs are checked.", "- [x] Docs are checked."),
}


class PullRequest:
    """A git repository with a base commit and a pull request on top of it."""

    def __init__(self, folder, copy_of=None):
        self.folder = folder / "repo"
        self.event = folder / "event.json"
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        if copy_of:
            shutil.copytree(copy_of.folder, self.folder)
            self.base = copy_of.base
        else:
            self.folder.mkdir()
            self.git("init", "-q")
            self.base = self.commit(BASE_FILES)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.folder, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, files, message="Change some files"):
        """Write these files (None deletes one) and return the new commit."""
        for name, text in files.items():
            path = self.folder / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def check(self, description=DESCRIPTION, files=CHANGE, labels=(), title="Count runs twice", message="Count"):
        head = self.commit(files, message)
        self.event.write_text(json.dumps({"pull_request": {
            "number": 70, "title": title, "body": description, "labels": [{"name": name} for name in labels],
            "base": {"sha": self.base, "ref": "main", "repo": {"full_name": REPO}},
            "head": {"sha": head, "ref": "docs/27-runs"}}}))
        done = subprocess.run([sys.executable, str(SCRIPT), str(self.event)], cwd=self.folder, env=self.env,
                              capture_output=True, text=True)
        assert "Traceback" not in done.stderr, done.stderr
        return done


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    """One repository with the base commit, which each test copies: making it anew every time is slow."""
    return PullRequest(tmp_path_factory.mktemp("prepared"))


@pytest.fixture
def pull_request(tmp_path, prepared):
    return PullRequest(tmp_path, copy_of=prepared)


def assert_fails(done, *parts):
    """The check is red, and one of its lines has all of these parts."""
    assert done.returncode == 1, done.stdout + done.stderr
    assert any(all(part in line for part in parts) for line in done.stdout.splitlines()), done.stdout


def assert_passes(done):
    assert done.returncode == 0, done.stdout + done.stderr


# --- the sections ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("description", ["", None, "Fixes the runner."])
def test_a_description_without_the_sections_fails_and_names_each_one(pull_request, description):
    done = pull_request.check(description)
    for section in ["Summary", "Evidence", "Merge Danger", "Records"]:
        assert_fails(done, f'"## {section}"', "missing")


def test_a_complete_description_passes(pull_request):
    assert_passes(pull_request.check())


def test_the_template_left_unfilled_fails_in_every_section(pull_request):
    done = pull_request.check((ROOT / ".github" / "pull_request_template.md").read_text())
    assert not any("is missing. Copy it" in line for line in done.stdout.splitlines()), done.stdout
    for part in ["Summary", "Before", "After", "Door", "Blast Radius", "Ticket", "New terms", "New decision", "Docs"]:
        assert_fails(done, f'"{part}"')


def replaced(text, *replacements):
    """The text with each (old, new) pair replaced; every old text must be there."""
    for old, new in replacements:
        assert old in text, old
        text = text.replace(old, new)
    return text


@pytest.mark.parametrize("old, new, part", [
    ("```text\nrun\n└── finish\n```\n", "", '"Summary"'),
    ("```text\nrun\n└── finish\n```\n", "```text\n\n```\n", '"Summary"'),
    ("- **Before:** `test_a_run_finishes` fails.\n", "", '"Before"'),
    ("`test_a_run_finishes` fails.", "", '"Before"'),
    ("`test_a_run_finishes` passes.", "<test run, output or screenshot>", '"After"'),
    ("two-way", "sliding", '"Door"'),
    ("**Door:** two-way", "", '"Door"'),
    ("**Blast Radius:** runner", "**Blast Radius:**", '"Blast Radius"'),
    ("**Blast Radius:** runner", "**Blast Radius:** the whole runner", '"Blast Radius"'),
    ("**Blast Radius:** runner", "**Blast Radius:** ?", '"Blast Radius"'),
    ("two-way", "one-way or two-way", '"Door"'),
    ("- **After:** `test_a_run_finishes` passes.", "```text\nAfter: 1 passed\n```", '"After"'),
])
def test_an_unfilled_part_of_a_section_fails_and_names_it(pull_request, old, new, part):
    assert_fails(pull_request.check(replaced(DESCRIPTION, (old, new))), part)


def test_a_one_way_door_needs_a_description_of_what_cannot_be_undone(pull_request):
    one_way = replaced(DESCRIPTION, ("two-way", "one-way"), ("decision:** none", "decision:** none, it follows ADR 1"))
    assert_fails(pull_request.check(one_way), '"Door"', "undone")
    for old, new in [("one-way\n", "one-way\n\nOld step logs are deleted.\n"),
                     ("one-way\n", "one-way, old step logs are deleted\n"),
                     ("Radius:** runner\n", "Radius:** runner\n\nOld step logs are deleted.\n")]:
        assert_passes(pull_request.check(replaced(one_way, (old, new))))


@pytest.mark.parametrize("old, new", [
    ("- **Before:** `test_a_run_finishes` fails.", "- **Before** — `test_a_run_finishes` fails."),
    ("- **Before:** `test_a_run_finishes` fails.", "- **Before:**\n\n  ```text\n  1 failed\n  ```\n"),
    ("`test_a_run_finishes` fails.", '<img width="600" src="https://example.com/before.png">'),
    ("**Blast Radius:** runner", "**Blast Radius:** runner\n\nLong runs take twice as long."),
    ("└── finish", "└── finish\n## Records\n**Door:** in a sketch"),
    ("```text\nrun\n└── finish\n```", "````markdown\n```text\n## Records\n```\n## Evidence\n````"),
    ("run\n└── finish\n```\n", "run --> finish\n```\n\n```testbed/runner.py``` changes, and `<!--` stays.\n"),
    ("```text\nrun", "`<!--` opens a comment.\n\n```mermaid\ngraph TD\nrun --> finish"),
    ("## Summary", "<!-- the check reads\nthis description -->\n\n## Summary"),
    ("**Door:** two-way", "**Door:** Two-way."), ("**Door:** two-way", "**Door:** **two-way**, revert the commit"),
    ("## Merge Danger", "## Merge danger"), ("**Blast Radius:**", "**Blast radius:**"),
    ("**New terms:**", "**New Terms:**"),
    ("- **Before:** `test_a_run_finishes` fails.\n- **After:** `test_a_run_finishes` passes.",
     "Ran `pytest tests/test_runner.py`:\n\n- **Before:** 1 failed\n- **After:** 1 passed"),
])
def test_other_ways_to_fill_a_section_pass(pull_request, old, new):
    assert_passes(pull_request.check(replaced(DESCRIPTION, (old, new))))


def test_a_description_written_on_github_with_windows_line_ends_passes(pull_request):
    assert_passes(pull_request.check(DESCRIPTION.replace("\n", "\r\n")))


# --- the code the description names -------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [
    "testbed/deep/new.py", "model_types/vla/manifest.json", "scripts/chat.py", ".github/workflows/tests.yml",
    "docker/fake-server/entrypoint.sh", "simulators/mock_sim_process.py", "tests/test_new.py",
    "examples/simulators/grid-world/grid_world.py", "test_plugins/flicker/module.py", "llm_backends/fixed/manifest.json",
])
def test_an_unnamed_code_file_or_new_test_file_fails_and_is_listed(pull_request, path):
    files = {**CHANGE, path: "x = 1\n"}
    assert_fails(pull_request.check(files=files), path)
    named = replaced(DESCRIPTION, ("counts runs twice.", f"counts runs twice, and `{path}` is new."))
    assert_passes(pull_request.check(named, files))


def test_every_unnamed_file_is_listed_and_the_named_one_is_not(pull_request):
    done = pull_request.check(files={**CHANGE, "testbed/request.py": "REQUEST = 2\n", "scripts/a.py": "A = 1\n"})
    assert_fails(done, "testbed/request.py")
    assert_fails(done, "scripts/a.py")
    assert "testbed/runner.py" not in done.stdout


def test_docs_tickets_edited_tests_and_example_models_need_no_naming(pull_request):
    assert_passes(pull_request.check(files={
        **CHANGE, "README.md": "# New\n", "models/example.npz": "x", "requirements.txt": "numpy\n",
        f"{TICKETS}/60-other.md": "# 60\n"}))


@pytest.mark.parametrize("mention", [
    "testbed/runner.pyx", "testbed/runner.py.orig", "testbed/runner", "runner.py", "mytestbed/runner.py",
    "<!-- testbed/runner.py -->",
])
def test_a_file_is_named_by_its_full_path_only(pull_request, mention):
    assert_fails(pull_request.check(replaced(DESCRIPTION, ("`testbed/runner.py`", mention))), "testbed/runner.py")


@pytest.mark.parametrize("mention", [
    "testbed/runner.py.", "(testbed/runner.py)", "./testbed/runner.py", "testbed/runner.py:12",
    "[runner](https://github.com/shay7210/robot-ml-testbed/blob/main/testbed/runner.py)",
])
def test_a_full_path_counts_inside_a_sentence_or_a_link(pull_request, mention):
    assert_passes(pull_request.check(replaced(DESCRIPTION, ("`testbed/runner.py`", mention))))


def test_a_deleted_file_is_named_and_a_renamed_one_goes_by_its_new_path(pull_request):
    files = {**CHANGE, "testbed/request.py": None, "testbed/runner.py": None, "testbed/engine.py": "RUNS = 1\n"}
    done = pull_request.check(files=files)
    assert_fails(done, "testbed/request.py")
    assert_fails(done, "testbed/engine.py")
    assert_passes(pull_request.check(replaced(
        DESCRIPTION, ("`testbed/runner.py`", "`testbed/engine.py` replaces `testbed/request.py`, and")), files={}))


def test_code_moved_out_of_a_code_folder_is_named(pull_request):
    files = {**CHANGE, "testbed/request.py": None, "attic/request.py": BASE_FILES["testbed/request.py"]}
    assert_fails(pull_request.check(files=files), "attic/request.py")


def test_only_the_pull_requests_own_changes_count_when_main_has_moved_on(pull_request):
    start = pull_request.base
    pull_request.base = pull_request.commit({"testbed/request.py": "REQUEST = 3\n"})
    pull_request.git("checkout", "-q", start)
    assert_passes(pull_request.check())


# --- the evidence names a test -----------------------------------------------------------------------------------


@pytest.mark.parametrize("before, passes", [
    ("`test_a_run_finishes` fails", True),
    ("tests/test_runner.py: 1 failed", True),
    ("1 failed", False),
    ("`test_a_run_finishes_twice` fails", False),
])
def test_evidence_names_a_changed_test_when_the_pull_request_changes_one(pull_request, before, passes):
    done = pull_request.check(replaced(
        DESCRIPTION, ("`test_a_run_finishes` fails", before), ("`test_a_run_finishes` passes", "all pass")))
    if passes:
        assert_passes(done)
    else:
        assert_fails(done, "Evidence", "tests/test_runner.py")


def test_evidence_needs_no_test_name_when_no_test_changes(pull_request):
    files = {name: text for name, text in CHANGE.items() if not name.startswith("tests/")}
    assert_passes(pull_request.check(replaced(
        DESCRIPTION, ("`test_a_run_finishes` fails", "red"), ("`test_a_run_finishes` passes", "green")), files))


# --- the records -------------------------------------------------------------------------------------------------


def records(**lines):
    """The complete description with these record lines replaced (None leaves the line out)."""
    text = DESCRIPTION
    for name, value in lines.items():
        name = name.replace("_", " ")
        old = next(line for line in text.splitlines() if line.startswith(f"- **{name}:**"))
        text = text.replace(old + "\n", "" if value is None else f"- **{name}:** {value}\n")
    return text


@pytest.mark.parametrize("name", ["Ticket", "New_terms", "New_decision", "Docs"])
@pytest.mark.parametrize("value", [None, "", "...", "<the terms this adds>"])
def test_an_empty_or_missing_record_line_fails(pull_request, name, value):
    assert_fails(pull_request.check(records(**{name: value})), f'"{name.replace("_", " ")}"')


def glossary(*terms):
    return BASE_FILES["GLOSSARY.md"] + "".join(f"\n**{term}**:\nWhat it is.\n" for term in terms)


def test_every_new_term_is_added_to_the_glossary(pull_request):
    described = records(New_terms="**Launch recipe**, `machine survey`")
    done = pull_request.check(described, {**CHANGE, "GLOSSARY.md": glossary("Launch recipe")})
    assert_fails(done, "machine survey", "GLOSSARY.md")
    assert "Launch recipe" not in done.stdout
    assert_passes(pull_request.check(described, {"GLOSSARY.md": glossary("Launch recipe", "Machine survey")}))


@pytest.mark.parametrize("value", [
    "Launch recipe and machine survey", "**Launch recipe** (setup, start command), **Machine survey**",
    "\n  - Launch recipe\n  - Machine survey", "\n\n  - Launch recipe: how a process starts\n  - Machine survey",
])
def test_other_ways_to_list_new_terms_pass(pull_request, value):
    files = {**CHANGE, "GLOSSARY.md": glossary("Launch recipe", "Machine survey")}
    assert_passes(pull_request.check(records(New_terms=value), files))


def test_a_term_the_glossary_already_had_is_not_new(pull_request):
    assert_fails(pull_request.check(records(New_terms="Plan"), {**CHANGE, "GLOSSARY.md": glossary("Skill")}), '"Plan"')


ADR = "docs/adr/0002-runs-are-counted.md"


def test_a_new_decision_links_an_adr_the_pull_request_adds_or_changes(pull_request):
    described = records(New_decision=f"[ADR 2]({ADR})")
    assert_fails(pull_request.check(described), ADR)
    assert_passes(pull_request.check(described, {ADR: "# Runs are counted\n"}))


def test_a_new_decision_without_a_link_fails(pull_request):
    assert_fails(pull_request.check(records(New_decision="runs are counted")), '"New decision"', "docs/adr/")


@pytest.mark.parametrize("value", ["none", "None.", "none, because"])
def test_a_one_way_door_without_an_adr_needs_a_reason(pull_request, value):
    one_way = replaced(DESCRIPTION, ("two-way", "one-way\n\nOld step logs are deleted."))
    done = pull_request.check(replaced(one_way, ("decision:** none", f"decision:** {value}")))
    assert_fails(done, '"New decision"', "one-way", "reason")
    assert_passes(pull_request.check(replaced(one_way, ("decision:** none", "decision:** none, it follows ADR 1"))))


def test_the_docs_line_names_docs_in_the_diff(pull_request):
    described = records(Docs="README.md, [spec](spec/spec.md)")
    done = pull_request.check(described, {**CHANGE, "README.md": "# New\n"})
    assert_fails(done, "spec/spec.md")
    assert "README.md" not in done.stdout
    assert_passes(pull_request.check(described, {"spec/spec.md": "# Spec\n"}))


@pytest.mark.parametrize("value", [
    "README.md", "./README.md", "[README](/README.md)", "\n\n  - README.md",
    f"[README](https://github.com/{REPO}/blob/main/README.md)",
    f"https://github.com/{REPO}/blob/docs/27-runs/README.md",
])
def test_other_ways_to_name_a_doc_pass(pull_request, value):
    assert_passes(pull_request.check(records(Docs=value), {**CHANGE, "README.md": "# New\n"}))


@pytest.mark.parametrize("value", ["none", "None.", "none, because", "updated", CI_TICKET])
def test_a_docs_line_without_a_doc_or_a_reason_fails(pull_request, value):
    assert_fails(pull_request.check(records(Docs=value)), '"Docs"')


def test_a_reason_left_as_a_placeholder_is_no_reason(pull_request):
    assert_fails(pull_request.check(records(Docs="none, because <reason>")), '"Docs"')


# --- the ticket --------------------------------------------------------------------------------------------------

ALL_TICKED = BASE_FILES[CI_TICKET].replace("- [ ]", "- [x]")


def ticket(issue, *boxes, link="GitHub issue: "):
    return f"# A ticket\n\n{link}{ISSUE_URL}/{issue}\n\n" + "".join(f"- [{box}] Something works.\n" for box in boxes)


@pytest.mark.parametrize("value", ["the CI ticket", CI_TICKET, "none", "No ticket:", "No ticket: <reason>",
                                   "No ticket: ...", "#27"])
def test_a_ticket_line_without_an_issue_or_a_reason_fails(pull_request, value):
    assert_fails(pull_request.check(records(Ticket=value)), '"Ticket"', "Refs #N")


@pytest.mark.parametrize("line", [
    "- **Ticket:** No ticket: a one-line fix", "- **No ticket:** a one-line fix", "- **Ticket:** none, a one-line fix",
])
def test_a_small_fix_states_why_it_has_no_ticket(pull_request, line):
    old = next(text for text in DESCRIPTION.splitlines() if text.startswith("- **Ticket:**"))
    assert_passes(pull_request.check(replaced(DESCRIPTION, (old, line))))


def test_an_issue_with_a_local_ticket_needs_the_ticket_named(pull_request):
    assert_fails(pull_request.check(records(Ticket="Refs #27")), "#27", CI_TICKET)


@pytest.mark.parametrize("issue", [2, 270])
def test_an_issue_without_a_local_ticket_needs_only_its_number(pull_request, issue):
    assert_passes(pull_request.check(records(Ticket=f"Refs #{issue}")))


def test_only_a_tickets_own_issue_counts_not_one_it_mentions(pull_request):
    mentions = ticket(34, " ") + f"\nIt comes after {ISSUE_URL}/32, and #32 is about the page.\n"
    assert_passes(pull_request.check(records(Ticket="Refs #32"), {**CHANGE, f"{TICKETS}/56-focus.md": mentions}))


def test_the_named_ticket_gets_at_least_one_more_ticked_box(pull_request):
    files = {name: text for name, text in CHANGE.items() if name != CI_TICKET}
    assert_fails(pull_request.check(files=files), CI_TICKET, "tick")
    reworded = BASE_FILES[CI_TICKET].replace("Merged.", "Merged at last.")
    assert_fails(pull_request.check(files={CI_TICKET: reworded}), CI_TICKET, "tick")
    assert_passes(pull_request.check(files={CI_TICKET: CHANGE[CI_TICKET]}))


def test_a_renamed_ticket_still_needs_a_newly_ticked_box(pull_request):
    new = f"{TICKETS}/51-ci.md"
    done = pull_request.check(records(Ticket=f"Refs #27, {new}"),
                              {**CHANGE, CI_TICKET: None, new: BASE_FILES[CI_TICKET]})
    assert_fails(done, new, "tick")


@pytest.mark.parametrize("words", [
    "Closes #27", "closes: #27", "Close #27", "Fix #27", "Fixes #27", "Resolved #27", "Closes GH-27",
    f"Closes {REPO}#27", f"Closes {ISSUE_URL}/27", f"Closes [#27]({ISSUE_URL}/27)",
])
def test_an_issue_closes_only_when_its_ticket_has_no_open_box(pull_request, words):
    described = records(Ticket=f"{words}, {CI_TICKET}")
    assert_fails(pull_request.check(described), "#27", CI_TICKET, "1 open box", "Refs #27")
    assert_passes(pull_request.check(described, {CI_TICKET: ALL_TICKED}))


def test_closing_an_issue_from_anywhere_github_reads_counts_too(pull_request):
    summary = replaced(DESCRIPTION, ("counts runs twice.", "counts runs twice. Fixes #27, and fixes #27 for good."))
    done = pull_request.check(summary)
    assert_fails(done, "description", "#27", CI_TICKET, "1 open box.")
    assert len(done.stdout.splitlines()) == 1, done.stdout
    assert_fails(pull_request.check(title="Fix #27: count runs twice"), "title", "#27", "1 open box.")
    done = pull_request.check(files={}, message="Count runs twice\n\nCloses #27")
    assert_fails(done, f"commit {pull_request.git('rev-parse', 'HEAD')[:7]}", "#27", "1 open box.")


@pytest.mark.parametrize("words", [
    "It rejects `Closes #27`.", "```text\nCloses #27\n```", "It fixes huggingface/lerobot#27.",
    "It fixes https://github.com/huggingface/lerobot/issues/27.",
])
def test_words_github_does_not_act_on_close_nothing(pull_request, words):
    assert_passes(pull_request.check(replaced(DESCRIPTION, ("counts runs twice.", f"counts runs twice.\n\n{words}"))))


@pytest.mark.parametrize("link", ["- **GitHub:** {}", "**GitHub:** <{}>", "**GitHub:** [#60]({})", "GitHub issue: {}"])
def test_a_ticket_may_link_its_issue_in_any_of_these_ways(pull_request, link):
    path = f"{TICKETS}/60-demo.md"
    text = "# Demo\n\n" + link.format(f"{ISSUE_URL}/60") + "\n\n- [x] Built.\n- [ ] Shown.\n"
    assert_fails(pull_request.check(records(Ticket=f"Closes #60, {path}"), {**CHANGE, path: text}), "#60", path)


def test_an_issue_with_two_tickets_closes_only_when_both_are_finished(pull_request):
    first, second = f"{TICKETS}/47-model.md", f"{TICKETS}/47-demo.md"
    pull_request.base = pull_request.commit({first: ticket(60, " "), second: ticket(60, " ", " ")})
    described = records(Ticket=f"Closes #60, {first}")
    assert_fails(pull_request.check(described, {**CHANGE, first: ticket(60, "x")}), "#60", second, "2 open boxes")
    assert_passes(pull_request.check(records(Ticket=f"Refs #60, {first}"), {}))
    both = records(Ticket=f"Closes #60, {first} and {second}")
    pull_request.base = pull_request.git("rev-parse", "HEAD")
    assert_passes(pull_request.check(both, {**CHANGE, second: ticket(60, "x", "x")}))


def test_an_issue_may_be_a_link(pull_request):
    assert_passes(pull_request.check(records(Ticket=f"Refs [#27]({ISSUE_URL}/27), {CI_TICKET}")))


# --- the no-docs-needed label ------------------------------------------------------------------------------------

LABEL = ["documentation", "no-docs-needed"]


def test_the_label_needs_only_a_reason_and_the_output_gives_it(pull_request):
    done = pull_request.check("No docs needed: a typo in the README", {"README.md": "# Robots\n"}, LABEL)
    assert_passes(done)
    assert "no-docs-needed" in done.stdout and "a typo in the README" in done.stdout


@pytest.mark.parametrize("description", [
    "", None, "No docs needed:", "No docs needed: <reason>", "No docs needed: ...", "A typo.",
    "No docs needed:\n\nGenerated with [a tool](https://example.com)",
])
def test_the_label_without_a_reason_fails(pull_request, description):
    assert_fails(pull_request.check(description, {"README.md": "# Robots\n"}, LABEL), '"No docs needed: <reason>"')


def test_the_label_is_refused_when_code_changes(pull_request):
    done = pull_request.check("No docs needed: a one-line fix", {"testbed/runner.py": "RUNS = 2\n"}, LABEL)
    assert_fails(done, "no-docs-needed", "testbed/runner.py")
    assert_fails(done, '"## Summary"')


def test_the_reason_without_the_label_is_not_enough(pull_request):
    assert_fails(pull_request.check("No docs needed: a typo", {"README.md": "# Robots\n"}), '"## Summary"')


# --- all together ------------------------------------------------------------------------------------------------


def test_every_problem_is_listed_at_once(pull_request):
    described = replaced(records(Docs="none", Ticket="soon"), ("two-way", "maybe"), ("`testbed/runner.py`", "It"))
    done = pull_request.check(described)
    for part in ['"Docs"', '"Ticket"', '"Door"', "testbed/runner.py"]:
        assert_fails(done, part)


@pytest.mark.parametrize("footer", ["\nGenerated with [a tool](https://example.com)\n", "\n- Generated with a tool\n"])
def test_a_footer_below_the_records_is_not_a_reason(pull_request, footer):
    assert_fails(pull_request.check(records(Docs="none") + footer), '"Docs"', "reason")
    assert_passes(pull_request.check(records(Docs="none, because nothing a\n  user sees changes") + footer))


def test_a_footer_does_not_fill_an_empty_last_line(pull_request):
    described = records(Ticket=None) + "- **No ticket:**\n\nGenerated with [a tool](https://example.com)\n"
    assert_fails(pull_request.check(described), '"Ticket"', "Refs #N")


def test_no_new_decision_may_name_the_adr_it_follows(pull_request):
    assert_passes(pull_request.check(records(New_decision="none, it follows docs/adr/0001-planners-propose.md")))


PULL_REQUEST_61 = """\
A .github/workflows/tests.yml
M .gitignore
M .scratch/robot-ml-testbed/issues/40-model-process.md
M .scratch/robot-ml-testbed/issues/41-environment-process.md
M .scratch/robot-ml-testbed/issues/42-remote-machines-and-read-only-tools.md
M .scratch/robot-ml-testbed/issues/43-command-approval.md
M .scratch/robot-ml-testbed/issues/44-scheduler-and-output-folder.md
M .scratch/robot-ml-testbed/issues/45-run-interview.md
M .scratch/robot-ml-testbed/issues/46-live-views-per-model-type.md
M .scratch/robot-ml-testbed/issues/47-yolo-as-a-vla-model-process.md
M CLAUDE.md
A README.md
M model_types/llm-planner/manifest.json
M model_types/vla/manifest.json
M requirements-dev.txt
A spec/README.md
R100 .scratch/robot-ml-testbed/spec-remote-machines.md spec/spec-remote-machines.md
R100 .scratch/robot-ml-testbed/spec-v1.md spec/spec-v1.md
R100 .scratch/robot-ml-testbed/spec.md spec/spec.md
M testbed/request.py
M testbed/runner.py
M testbed/secrets.py
M tests/test_claude_cli.py
M tests/test_fake_server.py
A tests/test_hardware.py
M tests/test_remote_machines.py
M tests/test_remote_runs.py
M tests/test_video_only.py
M tests/test_vla_plugin.py
"""


def test_pull_request_61_as_it_was_written_fails_and_names_the_code_it_left_out(pull_request):
    before, after = {}, {}
    for status, path, *new in (line.split() for line in PULL_REQUEST_61.splitlines()):
        if status != "A":
            before[path] = f"{path}\n"
        after[path] = None if new else "changed = True\n"
        after.update({name: f"{path}\n" for name in new})
    after["tests/test_hardware.py"] = (
        "def test_disconnected_hardware_never_contacts_a_registered_machine():\n    pass\n")
    pull_request.base = pull_request.commit({"README.md": None, **before})

    done = pull_request.check((ROOT / "tests" / "pr_61_description.md").read_text(encoding="utf-8"), after)

    left_out = [".github/workflows/tests.yml", "model_types/llm-planner/manifest.json",
                "model_types/vla/manifest.json", "testbed/request.py", "testbed/runner.py", "testbed/secrets.py"]
    for path in left_out:
        assert_fails(done, path, "doesn't name it")
    assert_fails(done, '"## Records"', "missing")
    assert len(done.stdout.splitlines()) == len(left_out) + 1, done.stdout
