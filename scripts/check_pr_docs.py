"""Check that a pull request documents itself (spec/spec-27-pr-documentation.md).

    python scripts/check_pr_docs.py "$GITHUB_EVENT_PATH"

It reads the description, the title, the labels and the two commits from GitHub's pull request event file, and
what changed from git in the current folder. It uses no network and no secrets. Every problem is printed with what
to add, and any problem makes it exit with 1.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

CODE_FOLDERS = ("testbed/", "model_types/", "scripts/", ".github/", "docker/", "simulators/", "examples/",
                "test_plugins/", "llm_backends/")
TICKET_FOLDER = ".scratch/robot-ml-testbed/issues/"
LABEL = "no-docs-needed"

SECTIONS = ["Summary", "Evidence", "Merge Danger", "Records"]
RECORDS = ["Ticket", "New terms", "New decision", "Docs"]

REPO_NAME = r"[\w.-]+/[\w.-]+"
CLOSING = r"close[sd]?|fix(?:e[sd])?|resolve[sd]?"  # GitHub closes the issue for any of these words

# A fenced block, code inside a line, or a comment: nothing in these is read as a heading, a name or an instruction.
NOT_PROSE = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,})[^`\n]*\n(?P<body>.*?)(?:^[ \t]*(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|`[^`\n]+`|<!--.*?-->", flags=re.M | re.S)


# --- what the pull request changes ---------------------------------------------------------------------------------


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def text_at(commit, path):
    """A file as it is in this commit, or "" if it isn't there."""
    done = subprocess.run(["git", "show", f"{commit}:{path}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


class Change(NamedTuple):
    status: str  # git's letter: A added, M modified, D deleted, R renamed
    before: str  # the path before the pull request


class Changes:
    """What the pull request changes, from the commit where it left the base branch to its head."""

    def __init__(self, base, head):
        self.head = head
        self.start = git("merge-base", base, head).strip()
        self.files = {}
        parts = iter(git("diff", "--name-status", "-z", "-M", self.start, head).split("\0"))
        for status in parts:
            if status:
                before = next(parts)
                self.files[next(parts) if status[0] == "R" else before] = Change(status[0], before)
        paths = git("ls-tree", "-r", "-z", "--name-only", head, TICKET_FOLDER).split("\0")
        self.tickets = {path: self.text(path) for path in paths if path.endswith(".md")}

    def text(self, path):
        return text_at(self.head, path)

    def text_before(self, path):
        """The file before the pull request, under its old name if it was renamed."""
        return text_at(self.start, self.files[path].before if path in self.files else path)

    def code(self):
        return [path for path, change in self.files.items()
                if path.startswith(CODE_FOLDERS) or change.before.startswith(CODE_FOLDERS)]

    def tests(self):
        return [path for path in self.files if path.startswith("tests/") and path.endswith(".py")]

    def new_tests(self):
        return [path for path in self.tests() if self.files[path].status == "A"]

    def tickets_of(self, issue):
        """The local tickets whose own GitHub line links this issue."""
        link = (rf"^[^\w\n]*GitHub(?: issue)?[^\w\n]+(?:\[[^\]\n]*\]\()?https://github\.com/{REPO_NAME}/issues/"
                rf"{issue}\b")
        return [path for path, text in self.tickets.items() if re.search(link, text, flags=re.M)]

    def commit_messages(self):
        """Short commit name -> message."""
        log = git("log", "--format=%H%x00%B%x01", f"{self.start}..{self.head}").split("\x01")
        return {name.strip()[:7]: message for name, _, message in (entry.partition("\0") for entry in log) if message}


# --- reading the description ---------------------------------------------------------------------------------------


def visible(description):
    """The description without comments and without placeholders such as <one word>. HTML with attributes stays."""
    text = "\n".join((description or "").splitlines())
    text = NOT_PROSE.sub(lambda found: "" if found.group().startswith("<!--") else found.group(), text)
    return re.sub(r"<[A-Za-z][^<>=/\n]*>", "", text)


def prose(text):
    """The text with everything in code blanked out, and every other character in its place."""
    return NOT_PROSE.sub(lambda found: re.sub(r"[^\n]", "\0", found.group()), text)


def sections_of(text):
    """The text under each "## " heading, by the heading in lower case."""
    sections, lines = {}, []
    for line, plain in zip(text.split("\n"), prose(text).split("\n")):
        if re.match(r"##\s+\S", plain):
            lines = sections.setdefault(line[2:].strip().lower(), [])
        else:
            lines.append(line)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def fields_of(section, names, one_paragraph=False):
    """The text after each of these names ("**Door:** two-way"), up to the next name. "" if it has no words.

    With one_paragraph it also ends at a blank line, so that a footer below the last name isn't part of it.
    """
    any_name = "|".join(names)
    known = {name.lower(): name for name in names}
    fields, name = dict.fromkeys(names, ""), None
    for line, plain in zip(section.split("\n"), prose(section).split("\n")):
        start = re.match(rf"\s*(?:[-*+]\s+)?(?:\*\*({any_name}):?\*\*:?|({any_name}):)[\s—–-]*", plain, flags=re.I)
        if start:
            name = known[(start.group(1) or start.group(2)).lower()]
            fields[name] = line[start.end():]
        elif name:
            after_blank = one_paragraph and fields[name].endswith("\n") and line.strip()
            if after_blank and (has_words(fields[name]) or not re.match(r"\s*[-*+]\s|\s", line)):
                name = None
            else:
                fields[name] += "\n" + line.rstrip()
    return {name: text.strip() if has_words(text) else "" for name, text in fields.items()}


def has_words(text):
    return re.search(r"\w", text) is not None


def has_path(text, path):
    """Whether the text has this full path, not as part of a longer name."""
    return re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w/-]|\.\w)", text) is not None


def reason_if_none(line):
    """The reason after "none" or "no ticket" ("" without one), or None if the line says something else."""
    said = re.match(r"(?:none|no ticket)\b(.*)", line, flags=re.S | re.I)
    return re.sub(r"^\W*(?:because\b)?\W*", "", said.group(1), flags=re.I) if said else None


def issues_in(text, words, repo):
    """The issues of this repo that follow one of these words: "Refs #27", or a link or GH-27 in its place."""
    issue = rf"\[?(?:({REPO_NAME})#|#|GH-|https://github\.com/({REPO_NAME})/issues/)(\d+)\b"
    found = re.findall(rf"\b(?:{words}):?\s+{issue}", text, flags=re.I)
    return list(dict.fromkeys(number for short, link, number in found
                              if (short or link or repo).lower() == repo.lower()))


# --- the rules: each returns what is wrong and what to add ---------------------------------------------------------


def problems_of(pull, changes):
    labelled = LABEL in [label["name"] for label in pull["labels"]]
    if labelled and not changes.code():
        return [] if label_reason(pull) else [
            f'The {LABEL} label needs one line in the description: "No docs needed: <reason>".']
    refused = [f"The {LABEL} label is refused, because this changes code: {', '.join(changes.code())}."]
    return (refused if labelled else []) + description_problems(pull, changes) + closing_problems(pull, changes)


def label_reason(pull):
    said = re.search(r"^\W*no docs needed:[ \t]*(\S.*)$", visible(pull["body"]), flags=re.M | re.I)
    return said.group(1).strip() if said and has_words(said.group(1)) else ""


def description_problems(pull, changes):
    text = visible(pull["body"])
    sections = sections_of(text)
    problems = [f'The section "## {name}" is missing. Copy it from .github/pull_request_template.md.'
                for name in SECTIONS if name.lower() not in sections]
    danger = fields_of(sections.get("merge danger", ""), ["Door", "Blast Radius"])
    if "summary" in sections:
        problems += summary_problems(sections["summary"])
    if "evidence" in sections:
        problems += evidence_problems(sections["evidence"], changes)
    if "merge danger" in sections:
        problems += danger_problems(danger)
    if "records" in sections:
        records = fields_of(sections["records"], RECORDS + ["No ticket"], one_paragraph=True)
        problems += ticket_problems(records, pull["base"]["repo"]["full_name"], changes)
        problems += [f'"{name}" under Records is empty.' for name in RECORDS[1:] if not records[name]]
        problems += terms_problems(records["New terms"], changes)
        problems += decision_problems(records["New decision"], doors_in(danger) == ["one-way"], changes)
        problems += docs_problems(records["Docs"], pull, changes)
    return problems + [f"{path} changes, but the description doesn't name it. Name it by its full path."
                       for path in changes.code() + changes.new_tests() if not has_path(text, path)]


def summary_problems(section):
    if any(found["body"] and found["body"].strip() for found in NOT_PROSE.finditer(section)):
        return []
    return ['"Summary" needs a fenced block that shows the change: a tree, a diagram, pseudocode or a diff sketch.']


def evidence_problems(section, changes):
    problems = [f'"{name}" under Evidence is empty. Add a test run, output or a screenshot.'
                for name, text in fields_of(section, ["Before", "After"]).items() if not text]
    changed = changes.tests()
    known = {Path(path).name for path in changed}
    for path in changed:
        known.update(re.findall(r"def (test_\w+)", changes.text(path)))
    if changed and not any(re.search(rf"\b{re.escape(name)}\b", section) for name in known):
        problems.append(f'"Evidence" must name a test this pull request changes, from: {", ".join(changed)}.')
    return problems


def doors_in(danger):
    return re.findall(r"one-way|two-way", danger["Door"].partition("\n")[0].lower())


def danger_problems(danger):
    problems = []
    if len(doors_in(danger)) != 1:
        problems.append('"Door" under Merge Danger must be one-way or two-way.')
    radius, _, below = danger["Blast Radius"].partition("\n")
    undone = re.sub(r"(?:one|two)-way(?: door)?", "", danger["Door"], flags=re.I) + below
    if doors_in(danger) == ["one-way"] and not has_words(undone):
        problems.append('"Door" is one-way, so say on the lines below it what can\'t be undone.')
    if not re.fullmatch(r"\S+", radius):
        problems.append('"Blast Radius" under Merge Danger must be one word.')
    return problems


def ticket_problems(records, repo, changes):
    line = records["Ticket"]
    issues = issues_in(line, rf"refs?|{CLOSING}", repo)
    if not issues and not records["No ticket"] and not reason_if_none(line):
        return ['"Ticket" under Records needs "Refs #N" or "Closes #N", or "No ticket:" and a reason.']
    problems = []
    for issue in issues:
        tickets = changes.tickets_of(issue)
        named = [path for path in tickets if has_path(line, path)]
        if tickets and not named:
            problems.append(f'"Ticket" must name the local ticket of #{issue}: {" or ".join(tickets)}.')
        if named and not any(boxes(changes.text(path), "x") > boxes(changes.text_before(path), "x") for path in named):
            problems.append(f"{' and '.join(named)} has no newly ticked box. Tick at least one that this pull "
                            "request covers.")
    return problems


def closing_problems(pull, changes):
    """An issue closes only when all of its local tickets are finished, wherever GitHub reads the closing words."""
    sources = {"title": pull["title"], "description": prose(visible(pull["body"]))}
    sources.update({f"message of commit {name}": text for name, text in changes.commit_messages().items()})
    problems = []
    for source, text in sources.items():
        for issue in issues_in(text, CLOSING, pull["base"]["repo"]["full_name"]):
            for path in changes.tickets_of(issue):
                left = boxes(changes.text(path), " ")
                if left:
                    problems.append(f"The {source} would close #{issue}, but {path} has {left} open "
                                    f'{"box" if left == 1 else "boxes"}. Finish the ticket, or write "Refs #{issue}".')
    return problems


def boxes(ticket, mark):
    return len(re.findall(rf"^\s*[-*+] \[{mark}\]", ticket, flags=re.M | re.I))


def terms_problems(line, changes):
    if reason_if_none(line) is not None:
        return []
    before, after = (set(re.findall(r"^\*\*(.+?)\*\*:", text.lower(), flags=re.M))
                     for text in (changes.text_before("GLOSSARY.md"), changes.text("GLOSSARY.md")))
    terms = []
    for item in re.split(r"[,;\n]", re.sub(r"\([^()]*\)", "", line)):
        term = re.split(r"[:—–]", item)[0].strip(' *+-`."')  # "Launch recipe: how a process starts"
        terms += [term] if term.lower() in after else re.split(r"(?:^|\s+)and\s+", term)
    return [f'"{term}" is named as a new term, but this pull request doesn\'t add it to GLOSSARY.md.'
            for term in terms if term and term.lower() not in after - before]


def decision_problems(line, one_way, changes):
    if not line:
        return []
    reason = reason_if_none(line)
    if reason is not None:
        return [] if reason or not one_way else [
            '"New decision" is none, but the door is one-way. Link an ADR, or add the reason why none is needed.']
    adrs = re.findall(r"docs/adr/[\w.-]+\.md", line)
    if not adrs:
        return ['"New decision" must be none, or link the ADR in docs/adr/ that this pull request adds or changes.']
    return [f"{path} is named as a new decision, but this pull request doesn't add or change it."
            for path in dict.fromkeys(adrs) if path not in changes.files]


def docs_problems(line, pull, changes):
    if not line:
        return []
    reason = reason_if_none(line)
    if reason is not None:
        return [] if reason else ['"Docs" is none without a reason. Write "none, because ..." or name the docs.']
    branches = "|".join(re.escape(pull[side]["ref"]) for side in ("head", "base"))
    line = re.sub(rf"https://github\.com/{REPO_NAME}/blob/(?:{branches}|[^/\s]+)/|(?<![\w.])\.?/", "", line)
    docs = [path for path in re.findall(r"[\w./-]+\.md\b", line) if not path.startswith(TICKET_FOLDER)]
    if not docs:
        return ['"Docs" must name the Markdown docs this pull request changes (a ticket doesn\'t count), or say '
                '"none, because ...".']
    return [f'"Docs" names {path}, but this pull request doesn\'t change it.'
            for path in dict.fromkeys(docs) if path not in changes.files]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("event", help="GitHub's pull request event file")
    pull = json.loads(Path(parser.parse_args(argv).event).read_text(encoding="utf-8"))["pull_request"]
    problems = problems_of(pull, Changes(pull["base"]["sha"], pull["head"]["sha"]))
    for problem in problems:
        print(f"- {problem}")
    if not problems:
        reason = label_reason(pull)
        print(f"The {LABEL} label was used. Reason: {reason}" if reason else "This pull request documents itself.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
