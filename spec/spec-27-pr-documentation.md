# Spec #27: Every Pull Request Documents Itself

Status: approved by shshalom on 2026-12-24, including the points in "Added while writing". Built with local ticket 51.

Source: [GitHub issue 27](https://github.com/shay7210/robot-ml-testbed/issues/27) and [local ticket 51](../.scratch/robot-ml-testbed/issues/51-ci-tests.md). This spec covers the part of the issue that isn't built: the documentation check and the repo settings around it. The test workflow is already on `main`. Where this spec and the issue's comments differ, this spec holds.

## Problem Statement

Three people and several coding agents change this repo. A reviewer often can't tell from a pull request what changed, why, how it was tested, or which ticket it belongs to.

- **No pull request has ever been merged.** `main` was updated directly, so nothing was reviewed on the way in.
- **Descriptions miss things.** PR #61 changes `testbed/secrets.py`, and its description never says so.
- **Tickets fall behind.** Tickets 40–46 and 48 are built and their GitHub issues are closed, but none of their 110 boxes is ticked.
- **GitHub can't block a merge here.** It refuses branch protection for a private repo on the current plan.

## Solution

Every change reaches `main` through a pull request whose description follows one template. A CI job, `pr-docs`, reads the description and the diff. It turns red when something is missing and says what to add. The description then becomes the merge commit's message, so git keeps it.

The template:

````markdown
## Summary

<at least one fenced block: a diagram, tree, pseudocode or diff sketch>

## Evidence

- **Before:** <test run, output or screenshot>
- **After:** <test run, output or screenshot>

## Merge Danger

**Door:** <one-way or two-way>

**Blast Radius:** <one word>

## Records

- **Ticket:** Refs #27, `.scratch/robot-ml-testbed/issues/51-ci-tests.md`
- **New terms:** none
- **New decision:** none
- **Docs:** none, because <reason>
````

The first three sections are the `pr` skill's template. "Records" is this repo's own.

## Decisions

### D1: Changes reach `main` only through pull requests

- **Decided:** `main` becomes the default branch. `CLAUDE.md` gains two rules: every change reaches `main` through a pull request, and nobody merges one that is red. PR #61 is closed, because `main` already has its commits.
- **Dropped:** branch protection, until the plan is upgraded or the repo becomes public.
- **Cost:** a red check is only a mark. Someone can still merge past it or push to `main`.

### D2: The author states new terms and decisions

- **Decided:** two required lines, which CI compares with the diff.
  - `New terms:` is "none" or the terms. Each one must be added to `GLOSSARY.md` in the same pull request.
  - `New decision:` is "none" or a link to an ADR that the same pull request adds or changes. For a one-way door, "none" needs a reason.
- **Rejected:** guessing from paths or keywords, which can't recognise a new term, and an LLM reviewer, which needs an API key in CI.
- **Cost:** an author can wrongly write "none". Code review has to catch that.

### D3: The description names the code it changes

- **Decided:** it names every changed file in a code folder, and every new test file. The code folders are `testbed/`, `model_types/`, `scripts/`, `.github/`, `docker/`, `simulators/`, `examples/`, `test_plugins/` and `llm_backends/`.
- **Not needed:** docs, tickets and edited tests.
- **Models:** users bring their own models, and git doesn't hold them. `model_types/` is the testbed's plugin code, not models. `models/` holds a few tiny examples and isn't a code folder.
- **Rejected:** naming every changed file. PR #61 changed 29.

### D4: The `no-docs-needed` label

- **Decided:** the label replaces the whole check with one line, `No docs needed: <reason>`. The job prints that the label was used, and why. It is refused when the pull request changes a file in a code folder.
- **Meant for:** typos, docs, specs, tickets, tests and dependency bumps.
- **Cost:** even a one-line fix in a code folder needs a description.

### D5: Glossary wording is left to code review

- **Decided:** CI doesn't check wording.
- **Why:** PR #61's 35-line description has 37 matches for words the glossary says to avoid, mostly ordinary uses of "test" and "run".

### D6: The merge commit keeps the record

- **Decided:** GitHub writes the pull request's title and description into the merge commit, and into the squash commit. Rebase merging is turned off, because it leaves no commit to hold them.
- **Rejected:** a file, `docs/changes/PR-<number>.md`. The number exists only after the pull request is open, so the file costs an extra commit and another full test run, and it can drift from the description.
- **Cost:** a merge made outside GitHub doesn't carry the description.

### D7: A `Docs:` line instead of path rules

- **Decided:** the line names the docs this pull request changed, or says "none" with a reason. CI checks that each named doc is in the diff.
- **Rejected:** failing every `testbed/` change without a doc change. Of 121 past commits that changed `testbed/`, 8 also changed the README, glossary, an ADR or a spec.

### D8: Tickets are kept up to date

- **Decided:** three rules.
  1. The `Ticket:` line has `Refs #N` or `Closes #N`. A small fix can write `No ticket: <reason>` instead.
  2. If a local ticket links to that issue, the line names the ticket file, and the pull request ticks at least one of its boxes.
  3. `Closes #N` fails while the ticket still has an open box. So does any other word GitHub closes an issue for, such as "Fixes #N", and it also counts in the title and in a commit message.
- **Cost:** work that waits for a lab machine stays on `Refs` until it is verified.

### D9: When the checks run

- **Decided:** tests run on pull requests and on pushes to `main`. `pr-docs` runs on every pull request, drafts included, and again when the description or a label changes.
- **Why:** today each push to an open pull request runs the suite twice, about 24 machine-minutes.
- **Cost:** a branch without a pull request gets no CI.

### D10: What closes #27

- **Decided:** #27 needs the manual Docker job to pass once. It can run for the first time when `main` is the default branch.
- **Dropped from #27:** lint, a build check of the model-type images, and scheduled mutation tests. The two images are large, need a GPU to run and haven't been verified on a lab machine. Lint and mutation tests can become their own issues; nothing in #27 depends on them.

## Added while writing

These were not discussed in the grilling. shshalom approved them with the spec:

- **A1:** `docker/` and `simulators/` count as code folders. The agreed list had only the first four, but both hold code, such as the fake Slurm. [Spec 1](spec-1-drop-in-plugins.md) added `examples/`, `test_plugins/` and `llm_backends/`, which hold plugin examples and code.
- **A2:** if an issue has several local tickets, `Closes #N` needs all of them finished. Issue #60 has two.
- **A3:** if the pull request changes a test, the "Evidence" section names at least one of the changed test files or test functions. This comes from the issue's third comment.
- **A4:** a doc, for the `Docs:` line, is any Markdown file except the local tickets.

## User Stories

1. As a reviewer, I want every pull request to show what changed in one picture, so that I understand it before reading the diff.
2. As a reviewer, I want the description to name the code files it changes, so that nothing slips in unmentioned.
3. As a reviewer, I want evidence from before and after, so that I can see that the change works.
4. As a reviewer, I want to know whether a change can be undone, so that I know how careful to be.
5. As an author, I want a template when I open a pull request, so that I know what to write.
6. As an author, I want a red check to list everything that is missing at once, so that I can fix it in one edit.
7. As an author, I want the check to run again when I edit the description, so that I don't have to push a commit.
8. As an author of a typo fix, I want to skip the template with a one-line reason, so that small changes stay cheap.
9. As an author of a small code fix, I want to state that it has no ticket, so that I don't have to invent one.
10. As a coding agent, I want the rules in `CLAUDE.md` and the messages in plain words, so that I can follow them without asking.
11. As the repo owner, I want tickets ticked in the pull request that does the work, so that the list of what is left is true.
12. As the repo owner, I want a closed issue to mean finished work, so that I don't have to check by hand.
13. As someone reading the history, I want the description in git, so that I can read it without GitHub.

## Implementation Decisions

- **The check** is a small script that uses only Python's standard library. It takes the pull request event file that GitHub provides, which also names the base and head commits. It prints every problem with what to add, and exits with an error if there is one.
- **No secrets and no API calls.** The description, title and labels come from the event file, and the changes and commit messages come from git. The job has read-only access to the repo.
- **The description is untrusted text.** The script reads it from the file. It is never placed in a shell command.
- **Its own workflow file.** Editing a description must rerun `pr-docs`, not the whole test suite.
- **Code is not read as prose.** A heading, a name or a closing word inside a fenced block or backticks doesn't count, as on GitHub. File paths count anywhere.
- **A footer isn't a reason.** Each line under "Records" ends at a blank line, because some tools add a footer to every description.
- **An unfilled template counts as empty.** HTML comments and the template's placeholders don't count as content.
- **Files are named by their full path** in the repo, anywhere in the description. A renamed file goes by its new path, and a deleted file is named too.
- **Tickets are matched by their issue link,** not by number. The local tickets and GitHub issues are numbered separately, and three ticket numbers (47, 49 and 53) are used twice.
- **Repo settings** are changed by hand, once: the default branch, the merge and squash messages, rebase merging, and the new label.
- **Known limit:** a pull request can change the check itself. The check would name those files, and review has to look at them.

## Testing Decisions

A good test checks what an author sees: whether the check passes, and which message it gives. It doesn't look inside the script.

**One seam:** run the script as CI does, with an event file and a temporary git repo that has real commits, and check the exit code and the printed messages. The tests run in the normal suite.

- Each rule has a case that passes and a case that fails.
- PR #61's real description and file list is one of the cases. It must fail, and the message must name `testbed/secrets.py`.
- A pull request with several problems lists all of them.

**Checked once on GitHub:** a real pull request goes red without its records and green after its description is edited, with no new commit.

## Out of Scope

- Judging whether a description is good, or whether "none" is true.
- Branch protection, lint, image builds and mutation tests.
- Ticking the boxes of tickets that are already built.
- Stopping someone from committing a model. Git ignores folders under `models/`, but not a file placed directly in it.
