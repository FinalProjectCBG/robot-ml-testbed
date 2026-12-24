"""The pr-docs check (ticket 51): every pull request documents itself.

Each test runs scripts/check_pr_docs.py as CI does: a pull request event file and a git repository with real
commits. It checks whether the check passes and what it prints.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_pr_docs.py"
TICKETS = ".scratch/robot-ml-testbed/issues"
CI_TICKET = f"{TICKETS}/51-ci-tests.md"
ISSUE_URL = "https://github.com/shay7210/robot-ml-testbed/issues"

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

    def __init__(self, folder):
        self.folder = folder / "repo"
        self.folder.mkdir()
        self.event = folder / "event.json"
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.git("init", "-q")
        self.base = self.commit(BASE_FILES)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.folder, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, files):
        """Write these files (None deletes one) and return the new commit."""
        for name, text in files.items():
            path = self.folder / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def check(self, description=DESCRIPTION, files=CHANGE, labels=()):
        head = self.commit(files)
        self.event.write_text(json.dumps({"pull_request": {
            "number": 70, "body": description, "labels": [{"name": name} for name in labels],
            "base": {"sha": self.base}, "head": {"sha": head}}}))
        done = subprocess.run([sys.executable, str(SCRIPT), str(self.event)], cwd=self.folder, env=self.env,
                              capture_output=True, text=True)
        assert "Traceback" not in done.stderr, done.stderr
        return done


@pytest.fixture
def pull_request(tmp_path):
    return PullRequest(tmp_path)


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
    for part in ["Summary", "Before", "After", "Door", "Blast Radius"]:
        assert_fails(done, f'"{part}"')


def without(text, *replacements):
    """The description with each (old, new) pair replaced; every old text must be there."""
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
])
def test_an_unfilled_part_of_a_section_fails_and_names_it(pull_request, old, new, part):
    assert_fails(pull_request.check(without(DESCRIPTION, (old, new))), part)


def test_a_one_way_door_needs_a_description_of_what_cannot_be_undone(pull_request):
    one_way = without(DESCRIPTION, ("two-way", "one-way"), ("decision:** none", "decision:** none, it follows ADR 1"))
    assert_fails(pull_request.check(one_way), '"Door"', "undone")
    described = without(one_way, ("one-way\n", "one-way\n\nOld step logs are deleted.\n"))
    assert_passes(pull_request.check(described))


@pytest.mark.parametrize("old, new", [
    ("- **Before:** `test_a_run_finishes` fails.", "- **Before** — `test_a_run_finishes` fails."),
    ("- **Before:** `test_a_run_finishes` fails.", "- **Before:**\n\n  ```text\n  1 failed\n  ```\n"),
    ("`test_a_run_finishes` fails.", '<img width="600" src="https://example.com/before.png">'),
    ("**Blast Radius:** runner", "**Blast Radius:** runner\n\nLong runs take twice as long."),
    ("└── finish", "└── finish\n## Records\n**Door:** in a sketch"),
])
def test_other_ways_to_fill_a_section_pass(pull_request, old, new):
    assert_passes(pull_request.check(without(DESCRIPTION, (old, new))))


def test_a_description_written_on_github_with_windows_line_ends_passes(pull_request):
    assert_passes(pull_request.check(DESCRIPTION.replace("\n", "\r\n")))


# --- the code the description names -------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [
    "testbed/deep/new.py", "model_types/vla/manifest.json", "scripts/chat.py", ".github/workflows/tests.yml",
    "docker/fake-server/entrypoint.sh", "simulators/mock_sim_process.py", "tests/test_new.py",
])
def test_an_unnamed_code_file_or_new_test_file_fails_and_is_listed(pull_request, path):
    files = {**CHANGE, path: "x = 1\n"}
    assert_fails(pull_request.check(files=files), path)
    named = without(DESCRIPTION, ("counts runs twice.", f"counts runs twice, and `{path}` is new."))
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
    assert_fails(pull_request.check(without(DESCRIPTION, ("`testbed/runner.py`", mention))), "testbed/runner.py")


@pytest.mark.parametrize("mention", [
    "testbed/runner.py.", "(testbed/runner.py)", "./testbed/runner.py", "testbed/runner.py:12",
    "[runner](https://github.com/shay7210/robot-ml-testbed/blob/main/testbed/runner.py)",
])
def test_a_full_path_counts_inside_a_sentence_or_a_link(pull_request, mention):
    assert_passes(pull_request.check(without(DESCRIPTION, ("`testbed/runner.py`", mention))))


def test_a_deleted_file_is_named_and_a_renamed_one_goes_by_its_new_path(pull_request):
    files = {**CHANGE, "testbed/request.py": None, "testbed/runner.py": None, "testbed/engine.py": "RUNS = 1\n"}
    done = pull_request.check(files=files)
    assert_fails(done, "testbed/request.py")
    assert_fails(done, "testbed/engine.py")
    assert_passes(pull_request.check(without(
        DESCRIPTION, ("`testbed/runner.py`", "`testbed/engine.py` replaces `testbed/request.py`, and")), files={}))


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
    done = pull_request.check(without(
        DESCRIPTION, ("`test_a_run_finishes` fails", before), ("`test_a_run_finishes` passes", "all pass")))
    if passes:
        assert_passes(done)
    else:
        assert_fails(done, "Evidence", "tests/test_runner.py")


def test_evidence_needs_no_test_name_when_no_test_changes(pull_request):
    files = {name: text for name, text in CHANGE.items() if not name.startswith("tests/")}
    assert_passes(pull_request.check(without(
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
@pytest.mark.parametrize("value", [None, "", "<the terms this adds>"])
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
    one_way = without(DESCRIPTION, ("two-way", "one-way\n\nOld step logs are deleted."))
    done = pull_request.check(without(one_way, ("decision:** none", f"decision:** {value}")))
    assert_fails(done, '"New decision"', "one-way", "reason")
    assert_passes(pull_request.check(without(one_way, ("decision:** none", "decision:** none, it follows ADR 1"))))


def test_the_docs_line_names_docs_in_the_diff(pull_request):
    described = records(Docs="README.md, [spec](spec/spec.md)")
    done = pull_request.check(described, {**CHANGE, "README.md": "# New\n"})
    assert_fails(done, "spec/spec.md")
    assert "README.md" not in done.stdout
    assert_passes(pull_request.check(described, {"spec/spec.md": "# Spec\n"}))


@pytest.mark.parametrize("value", ["none", "None.", "none, because", "updated", CI_TICKET])
def test_a_docs_line_without_a_doc_or_a_reason_fails(pull_request, value):
    assert_fails(pull_request.check(records(Docs=value)), '"Docs"')


def test_a_reason_left_as_a_placeholder_is_no_reason(pull_request):
    assert_fails(pull_request.check(records(Docs="none, because <reason>")), '"Docs"')


# --- the ticket --------------------------------------------------------------------------------------------------

ALL_TICKED = BASE_FILES[CI_TICKET].replace("- [ ]", "- [x]")


def ticket(issue, *boxes, link="GitHub issue: "):
    return f"# A ticket\n\n{link}{ISSUE_URL}/{issue}\n\n" + "".join(f"- [{box}] Something works.\n" for box in boxes)


@pytest.mark.parametrize("value", ["the CI ticket", CI_TICKET, "none", "No ticket:", "No ticket: <reason>", "#27"])
def test_a_ticket_line_without_an_issue_or_a_reason_fails(pull_request, value):
    assert_fails(pull_request.check(records(Ticket=value)), '"Ticket"', "Refs #N")


@pytest.mark.parametrize("line", [
    "- **Ticket:** No ticket: a one-line fix", "- **No ticket:** a one-line fix", "- **Ticket:** none, a one-line fix",
])
def test_a_small_fix_states_why_it_has_no_ticket(pull_request, line):
    old = next(text for text in DESCRIPTION.splitlines() if text.startswith("- **Ticket:**"))
    assert_passes(pull_request.check(without(DESCRIPTION, (old, line))))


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


@pytest.mark.parametrize("words", ["Closes #27", "closes: #27", "Fixes #27", "Resolved #27",
                                   "Closes shay7210/robot-ml-testbed#27", f"Closes {ISSUE_URL}/27"])
def test_an_issue_closes_only_when_its_ticket_has_no_open_box(pull_request, words):
    described = records(Ticket=f"{words}, {CI_TICKET}")
    assert_fails(pull_request.check(described), "#27", CI_TICKET, "1 open box", "Refs #27")
    assert_passes(pull_request.check(described, {CI_TICKET: ALL_TICKED}))


def test_closing_an_issue_from_another_section_counts_too(pull_request):
    assert_fails(pull_request.check(without(DESCRIPTION, ("counts runs twice.", "counts runs twice. Fixes #27."))),
                 "#27", "1 open box")


def test_an_issue_with_two_tickets_closes_only_when_both_are_finished(pull_request):
    first, second = f"{TICKETS}/47-model.md", f"{TICKETS}/47-demo.md"
    pull_request.base = pull_request.commit({first: ticket(60, " "), second: ticket(60, " ", " ")})
    described = records(Ticket=f"Closes #60, {first}")
    assert_fails(pull_request.check(described, {**CHANGE, first: ticket(60, "x")}), "#60", second, "2 open boxes")
    assert_passes(pull_request.check(records(Ticket=f"Refs #60, {first}"), {}))
    assert_passes(pull_request.check(described, {second: ticket(60, "x", "x")}))


# --- the no-docs-needed label ------------------------------------------------------------------------------------

LABEL = ["documentation", "no-docs-needed"]


def test_the_label_needs_only_a_reason_and_the_output_gives_it(pull_request):
    done = pull_request.check("No docs needed: a typo in the README", {"README.md": "# Robots\n"}, LABEL)
    assert_passes(done)
    assert "no-docs-needed" in done.stdout and "a typo in the README" in done.stdout


@pytest.mark.parametrize("description", ["", None, "No docs needed:", "No docs needed: <reason>", "A typo."])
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
    described = without(records(Docs="none", Ticket="soon"), ("two-way", "maybe"), ("`testbed/runner.py`", "It"))
    done = pull_request.check(described)
    for part in ['"Docs"', '"Ticket"', '"Door"', "testbed/runner.py"]:
        assert_fails(done, part)


def test_a_footer_below_the_records_is_not_a_reason(pull_request):
    footer = "\nGenerated with [a tool](https://example.com)\n"
    assert_fails(pull_request.check(records(Docs="none") + footer), '"Docs"', "reason")
    assert_passes(pull_request.check(records(Docs="none, because nothing a\n  user sees changes") + footer))


def test_no_new_decision_may_name_the_adr_it_follows(pull_request):
    assert_passes(pull_request.check(records(New_decision="none, it follows docs/adr/0001-planners-propose.md")))


def test_pull_request_61_as_it_was_written_fails_and_names_the_code_it_left_out(pull_request):
    left_out = [".github/workflows/tests.yml", "model_types/llm-planner/manifest.json",
                "model_types/vla/manifest.json", "testbed/request.py", "testbed/runner.py", "testbed/secrets.py"]
    docs = [".gitignore", "CLAUDE.md", "README.md", "requirements-dev.txt", "spec/README.md",
            f"{TICKETS}/40-model-process.md", f"{TICKETS}/47-yolo-as-a-vla-model-process.md"]
    tests = ["tests/test_claude_cli.py", "tests/test_fake_server.py", "tests/test_remote_runs.py"]
    files = {path: "changed = True\n" for path in left_out + docs + tests}
    pull_request.base = pull_request.commit({path: "x = 1\n" for path in tests + left_out[1:]})
    files["tests/test_hardware.py"] = (
        "def test_disconnected_hardware_never_contacts_a_registered_machine():\n    pass\n")

    done = pull_request.check((ROOT / "tests" / "pr_61_description.md").read_text(encoding="utf-8"), files)

    for path in left_out:
        assert_fails(done, path, "doesn't name it")
    assert_fails(done, '"## Records"', "missing")
    assert len(done.stdout.splitlines()) == len(left_out) + 1, done.stdout
