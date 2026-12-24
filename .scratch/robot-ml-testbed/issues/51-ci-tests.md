# 51: CI: run the tests and check that every pull request is documented

**GitHub:** https://github.com/shay7210/robot-ml-testbed/issues/27

**Spec:** [Every pull request documents itself](../../../spec/spec-27-pr-documentation.md). D1–D10 and A1–A4 below refer to it.

**What to build:** The test workflow exists. This ticket adds the `pr-docs` check, the pull request template, the repo rules and settings that go with them, and one run of the manual Docker job.

**Status:** built and reviewed, except the "On GitHub" steps. shshalom approved the spec on 2026-12-24.

**Blocked by:** nothing.

## Tests in CI (built)

- [x] `.github/workflows/tests.yml` installs `requirements.txt` and `requirements-dev.txt` with pip caching and runs the suite on pushes and pull requests.
- [x] It runs on Python 3.9 and 3.12.
- [x] Tests that need Docker, a real SSH host, LIBERO, GPUs, model downloads or API keys are skipped. The Docker tests have a separate manual job.
- [x] The workflow uses no secrets.
- [x] The README has a status badge.
- [x] A pull request shows a green tests check, and a deliberately broken test makes it red (run 50335821029).

## The `pr-docs` check

Tested by running the script as CI does: an event file and a temporary git repo with real commits, checking the exit code and the messages. Each rule has a case that passes and a case that fails.

- [x] A complete description passes. An empty one, or the template left unfilled, fails.
- [x] "Summary" needs a fenced block. "Evidence" needs a filled "Before" and "After". "Merge Danger" needs a door, one-way or two-way, and a one-word blast radius. A one-way door also needs a description.
- [x] If the pull request changes a test, "Evidence" names at least one changed test file or test function. (A3)
- [x] The description names every changed file in a code folder and every new test file. The message lists the missing ones. Docs, tickets and edited tests aren't required. (D3, A1)
- [x] `New terms:` is "none", or every term it names is added to `GLOSSARY.md` in the same pull request. (D2)
- [x] `New decision:` is "none", or links an ADR that the pull request adds or changes. With a one-way door, "none" needs a reason. (D2)
- [x] `Docs:` names docs that are in the diff, or says "none" with a reason. (D7, A4)
- [x] `Ticket:` has `Refs #N` or `Closes #N`, or `No ticket:` with a reason. (D8)
- [x] If local tickets link to that issue, the `Ticket:` line names one of them, and the pull request ticks at least one of its boxes. (D8)
- [x] `Closes #N`, or any other word GitHub closes an issue for, fails while any local ticket of that issue has an open box. The title and commit messages count too. (D8, A2)
- [x] With the `no-docs-needed` label, only `No docs needed:` with a reason is required, and the output says the label was used and why. The label is refused when a file in a code folder changes. (D4)
- [x] All problems are listed at once, and each says what to add.
- [x] PR #61's real description and file list fails, and the message names `testbed/secrets.py`.

## Workflows, template and rules

- [x] `pr-docs` has its own workflow with read-only access and no secrets. It runs on every pull request, drafts included, and again when the description or a label changes. (D9)
- [x] Tests run on pull requests and on pushes to `main`, and no longer on pushes to other branches. (D9)
- [x] `.github/pull_request_template.md` has the template from the spec.
- [x] `CLAUDE.md` says that every change reaches `main` through a pull request, and that nobody merges one that is red. (D1)
- [x] The README describes the check and when CI runs.

## On GitHub

These change the shared repo, so each needs shshalom's go-ahead.

- [ ] `main` is the default branch. (D1)
- [ ] PR #61 is closed. (D1)
- [ ] Merge and squash commits carry the pull request's title and description, and rebase merging is off. (D6)
- [ ] The `no-docs-needed` label exists. (D4)
- [ ] The manual Docker job has passed once. (D10)
- [ ] A real pull request goes red without its records and green after its description is edited, with no new commit.

## Dropped

Branch protection (GitHub refuses it for a private repo on the current plan), lint, a build check of the model-type images, scheduled mutation tests, the rules file, and the `docs/changes/` record files. The spec gives the reasons.
