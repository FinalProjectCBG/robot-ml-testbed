"""Check that a pull request documents itself (spec/spec-27-pr-documentation.md).

    python scripts/check_pr_docs.py "$GITHUB_EVENT_PATH"

It reads the description, the labels and the two commits from GitHub's pull request event file, and what changed
from git in the current folder. It uses no network and no secrets. Every problem is printed with what to add, and
any problem makes it exit with 1.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CODE_FOLDERS = ("testbed/", "model_types/", "scripts/", ".github/", "docker/", "simulators/")
TICKET_FOLDER = ".scratch/robot-ml-testbed/issues/"
LABEL = "no-docs-needed"

SECTIONS = ["Summary", "Evidence", "Merge Danger", "Records"]
RECORDS = ["Ticket", "New terms", "New decision", "Docs"]

GITHUB_REPO = r"https://github\.com/[\w.-]+/[\w.-]+"
CLOSING = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"  # GitHub closes the issue for any of these words
ISSUE = rf":?\s+(?:[\w.-]+/[\w.-]+#|#|{GITHUB_REPO}/issues/)(\d+)\b"


# --- what the pull request changes ---------------------------------------------------------------------------------


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def text_at(commit, path):
    """A file as it is in this commit, or "" if it isn't there."""
    done = subprocess.run(["git", "show", f"{commit}:{path}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


class Changes:
    """What the pull request changes, from the commit where it left the base branch to its head."""

    def __init__(self, base, head):
        self.head = head
        self.start = git("merge-base", base, head).strip()
        self.files = {}  # path -> (status letter, path before)
        parts = iter(git("diff", "--name-status", "-z", "-M", self.start, head).split("\0"))
        for status in parts:
            if status:
                before = next(parts)
                path = next(parts) if status[0] in "RC" else before
                self.files[path] = (status[0], before)
        paths = git("ls-tree", "-r", "-z", "--name-only", head, TICKET_FOLDER).split("\0")
        self.tickets = {path: self.text(path) for path in paths if path.endswith(".md")}

    def text(self, path):
        return text_at(self.head, path)

    def text_before(self, path):
        """The file before the pull request, under its old name if it was renamed."""
        return text_at(self.start, self.files.get(path, ("", path))[1])

    def code(self):
        return [path for path, (_, before) in self.files.items()
                if path.startswith(CODE_FOLDERS) or before.startswith(CODE_FOLDERS)]

    def tests(self):
        return [path for path in self.files if path.startswith("tests/") and path.endswith(".py")]

    def new_tests(self):
        return [path for path in self.tests() if self.files[path][0] == "A"]

    def tickets_of(self, issue):
        """The local tickets whose own GitHub line links this issue."""
        link = rf"^\**GitHub(?: issue)?:\**\s+{GITHUB_REPO}/issues/{issue}\b"
        return [path for path, text in self.tickets.items() if re.search(link, text, flags=re.M)]


# --- reading the description ---------------------------------------------------------------------------------------


def visible(description):
    """The description without comments and without placeholders such as <one word>. HTML with attributes stays."""
    text = re.sub(r"<!--.*?-->", "", description or "", flags=re.S)
    return re.sub(r"<[A-Za-z][^<>=/\n]*>", "", text)


def sections_of(text):
    """The lines under each "## " heading, each with whether it is inside a fenced block."""
    sections, lines, fence = {}, None, None
    for line in text.splitlines():
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if marker and fence is None:
            fence = marker.group(1)
        elif marker and marker.group(1).startswith(fence):
            fence = None
        elif fence is None and re.match(r"##\s+\S", line):
            lines = sections.setdefault(line[2:].strip(), [])
        elif lines is not None:
            lines.append((line, fence is not None))
    return sections


def fields_of(lines, names, one_paragraph=False):
    """The text after each of these names ("**Door:** two-way"), up to the next one (or up to a blank line)."""
    any_name = "|".join(names)
    fields, name = {}, None
    for line, fenced in lines:
        start = None if fenced else re.match(
            rf"\s*(?:[-*+]\s+)?(?:\*\*({any_name}):?\*\*:?|({any_name}):)[\s—–-]*(.*)", line)
        if start:
            name = start.group(1) or start.group(2)
            fields[name] = start.group(3)
        elif one_paragraph and not line.strip():
            name = None
        elif name:
            fields[name] += "\n" + line
    return {name: text.strip() for name, text in fields.items()}


def has_path(text, path):
    """Whether the text has this full path, not as part of a longer name."""
    return re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w/-]|\.\w)", text) is not None


def none_and_reason(value):
    """(whether the line says "none" or "no ticket", the reason after it)"""
    said = re.match(r"(?:none|no ticket)\b(.*)", value, flags=re.S | re.I)
    reason = re.sub(r"^\W*(?:because\b)?\W*", "", said.group(1), flags=re.I) if said else ""
    return bool(said), reason


# --- the rules: each returns what is wrong and what to add ---------------------------------------------------------


def problems_of(description, changes):
    text = visible(description)
    sections = sections_of(text)
    evidence = fields_of(sections.get("Evidence", []), ["Before", "After"])
    danger = fields_of(sections.get("Merge Danger", []), ["Door", "Blast Radius"])
    records = fields_of(sections.get("Records", []), RECORDS + ["No ticket"], one_paragraph=True)
    door, _, undone = danger.get("Door", "").partition("\n")
    door = door.strip(" .`").lower()

    problems = [f'The section "## {name}" is missing. Copy it from .github/pull_request_template.md.'
                for name in SECTIONS if name not in sections]
    if "Summary" in sections:
        problems += summary_problems(sections["Summary"])
    if "Evidence" in sections:
        problems += evidence_problems(evidence, changes)
    if "Merge Danger" in sections:
        problems += danger_problems(door, undone, danger.get("Blast Radius", ""))
    if "Records" in sections:
        problems += ticket_problems(records, changes)
        problems += [f'"{name}" under Records is empty.' for name in RECORDS[1:] if not records.get(name)]
        problems += terms_problems(records.get("New terms", ""), changes)
        problems += decision_problems(records.get("New decision", ""), door == "one-way", changes)
        problems += docs_problems(records.get("Docs", ""), changes)
    problems += [f"{path} changes, but the description doesn't name it. Name it by its full path."
                 for path in changes.code() + changes.new_tests() if not has_path(text, path)]
    return problems + closing_problems(text, changes)


def summary_problems(lines):
    if any(fenced and line.strip() for line, fenced in lines):
        return []
    return ['"Summary" needs a fenced block that shows the change: a tree, a diagram, pseudocode or a diff sketch.']


def evidence_problems(evidence, changes):
    problems = [f'"{name}" under Evidence is empty. Add a test run, output or a screenshot.'
                for name in ["Before", "After"] if not re.search(r"\w", evidence.get(name, ""))]
    changed = changes.tests()
    known = {Path(path).name for path in changed}
    for path in changed:
        known.update(re.findall(r"def (test_\w+)", changes.text(path)))
    if changed and not any(re.search(rf"\b{re.escape(name)}\b", " ".join(evidence.values())) for name in known):
        problems.append(f'"Evidence" must name a test this pull request changes, from: {", ".join(changed)}.')
    return problems


def danger_problems(door, undone, blast_radius):
    problems = []
    if door not in ("one-way", "two-way"):
        problems.append('"Door" under Merge Danger must be one-way or two-way.')
    if door == "one-way" and not undone.strip():
        problems.append('"Door" is one-way, so say on the lines below it what can\'t be undone.')
    if not re.fullmatch(r"\S+", blast_radius.partition("\n")[0].strip()):
        problems.append('"Blast Radius" under Merge Danger must be one word.')
    return problems


def ticket_problems(records, changes):
    line = records.get("Ticket", "")
    issues = re.findall(rf"(?:\brefs?|{CLOSING}){ISSUE}", line, flags=re.I)
    if not issues:
        if records.get("No ticket") or none_and_reason(line)[1]:
            return []
        return ['"Ticket" under Records needs "Refs #N" or "Closes #N", or "No ticket:" and a reason.']
    problems = []
    for issue in issues:
        tickets = changes.tickets_of(issue)
        named = [path for path in tickets if has_path(line, path)]
        if tickets and not named:
            problems.append(f'"Ticket" must name the local ticket of #{issue}: {" or ".join(tickets)}.')
        problems += [f"{path} has no newly ticked box. Tick at least one that this pull request covers."
                     for path in named if boxes(changes.text(path), "x") <= boxes(changes.text_before(path), "x")]
    return problems


def closing_problems(text, changes):
    """An issue closes only when all of its local tickets are finished."""
    problems = []
    for issue in dict.fromkeys(re.findall(CLOSING + ISSUE, text, flags=re.I)):
        for path in changes.tickets_of(issue):
            left = boxes(changes.text(path), " ")
            if left:
                problems.append(f"This would close #{issue}, but {path} has {left} open box{'es' * (left > 1)}. "
                                f'Finish the ticket, or write "Refs #{issue}".')
    return problems


def boxes(ticket, mark):
    return len(re.findall(rf"^\s*[-*+] \[{mark}\]", ticket, flags=re.M | re.I))


def terms_problems(line, changes):
    if none_and_reason(line)[0]:
        return []
    before, after = (set(re.findall(r"^\*\*(.+?)\*\*:", text.lower(), flags=re.M))
                     for text in (changes.text_before("GLOSSARY.md"), changes.text("GLOSSARY.md")))
    terms = [term.strip(' *`."') for term in re.split(r"[,\n]", line)]
    return [f'"{term}" is named as a new term, but this pull request doesn\'t add it to GLOSSARY.md.'
            for term in terms if term and term.lower() not in after - before]


def decision_problems(line, one_way, changes):
    if not line:
        return []
    none, reason = none_and_reason(line)
    if none and one_way and not reason:
        return ['"New decision" is none, but the door is one-way. Link an ADR, or add the reason why none is needed.']
    if none:
        return []
    adrs = re.findall(r"docs/adr/[\w.-]+\.md", line)
    if not adrs:
        return ['"New decision" must be none, or link the ADR in docs/adr/ that this pull request adds or changes.']
    return [f"{path} is named as a new decision, but this pull request doesn't add or change it."
            for path in adrs if path not in changes.files]


def docs_problems(line, changes):
    if not line:
        return []
    none, reason = none_and_reason(line)
    if none:
        return [] if reason else ['"Docs" is none without a reason. Write "none, because ..." or name the docs.']
    line = re.sub(rf"{GITHUB_REPO}/blob/[^/\s]+/|(?<![\w.])\./", "", line)
    docs = [path for path in re.findall(r"[\w./-]+\.md\b", line) if not path.startswith(TICKET_FOLDER)]
    if not docs:
        return ['"Docs" must name the Markdown docs this pull request changes (a ticket doesn\'t count), or say '
                '"none, because ...".']
    return [f'"Docs" names {path}, but this pull request doesn\'t change it.'
            for path in docs if path not in changes.files]


# --- the label, and the command line -------------------------------------------------------------------------------


def label_reason(description):
    said = re.search(r"^\W*no docs needed:\W*(\w.*)$", visible(description), flags=re.M | re.I)
    return said.group(1).strip() if said else ""


def check(pull):
    """Print what is wrong with this pull request, and return whether anything is."""
    description = pull["body"]
    changes = Changes(pull["base"]["sha"], pull["head"]["sha"])
    labelled = LABEL in [label["name"] for label in pull["labels"]]
    if labelled and not changes.code():
        reason = label_reason(description)
        print(f"The {LABEL} label was used. Reason: {reason}" if reason else
              f'- The {LABEL} label needs one line in the description: "No docs needed: <reason>".')
        return not reason
    problems = problems_of(description, changes)
    if labelled:
        problems.insert(0, f"The {LABEL} label is refused, because this changes code: {', '.join(changes.code())}.")
    for problem in problems:
        print(f"- {problem}")
    if not problems:
        print("This pull request documents itself.")
    return bool(problems)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("event", help="GitHub's pull request event file")
    event = json.loads(Path(parser.parse_args(argv).event).read_text(encoding="utf-8"))
    return 1 if check(event["pull_request"]) else 0


if __name__ == "__main__":
    sys.exit(main())
