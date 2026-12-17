# 51: CI: run the test suite on every push and pull request

**GitHub:** https://github.com/shay7210/robot-ml-testbed/issues/27

**What to build:** There's no CI yet. There is no `.github/workflows`, and the suite (about 670 tests) only runs on the developer's Mac. Add GitHub Actions so every push and pull request runs the tests, and a broken change is visible before it gets merged.

**Status:** open

**Blocked by:** nothing. Better after the current remote-machines review loop, so that CI starts from a green suite.

- [ ] A workflow `.github/workflows/tests.yml` that runs on push and on pull requests to `main` and the feature branches. It installs `requirements.txt` and `requirements-dev.txt` with pip caching, then runs `pytest -q`.
- [ ] Python versions: the version used locally (3.9), plus one current version (3.12).
- [ ] Fast by default. Tests that need Docker, a real SSH host, LIBERO, GPUs, model downloads or API keys are skipped in CI, using the existing `skipif` and `importorskip` guards, or a marker such as `@pytest.mark.slow` or `lab`. They get a separate manual (`workflow_dispatch`) or nightly job.
- [ ] No secrets in CI. Nothing in the workflow reads real API keys. The stand-in and fake servers cover the agent and remote paths. Any key added later goes into GitHub encrypted secrets, never the repo.
- [ ] Optional second job: a Docker build check of the model-type Dockerfiles, without running the models.
- [ ] Optional: a lint step (ruff), and a mutation-testing spot check on a schedule, not on every push.
- [ ] A status badge in the README, and branch protection on `main` that requires the tests job to pass. The repo owner turns on branch protection.
- [ ] Done means: a pull request shows a green tests check, and a deliberately broken test makes it red.

## Pull request documentation check (requested by the user)
A second CI job, `pr-docs`, runs on every pull request and fails it when the documentation is missing.

1. **PR description:** the body is filled in, not empty or left as the template. It has a summary, says what changed and why, and says how it was tested. A `.github/pull_request_template.md` provides those sections.
2. **A linked ticket:** the PR names a GitHub issue (`Closes #N` / `Refs #N`) or a local ticket (`.scratch/robot-ml-testbed/issues/NN-*.md`).
3. **Docs change with the code.** A rules file, for example `.github/doc-rules.yml`, maps code paths to the docs they need:
   - changes in `testbed/` need a matching update to the README, an ADR, `GLOSSARY.md` or the linked ticket;
   - a new or changed `model_types/*/manifest.json` needs its vulnerability records and the type's docs updated;
   - a new runtime, environment or test plugin needs the matching "how to add" doc (see #1);
   - a new architecture decision, such as a new process protocol or a new security boundary, needs a new ADR in `docs/adr/`.
4. **Ticket kept up to date:** if the linked local ticket's checklist items are covered by the PR, they are ticked, and its status line is updated.
5. **An escape hatch:** a `no-docs-needed` label for typo fixes, dependency bumps and the like. It needs a reason in the PR body, and the job reports that it was used.

The checks are a small script, `scripts/check_pr_docs.py`, that reads the PR from the GitHub API and the diff from git. It has unit tests of its own, run in the normal tests job, covering each rule passing and failing. Done means a PR with no description, no ticket link, or a `testbed/` change with no doc change shows a red `pr-docs` check with a message saying what to add.

### Each pull request documents itself (clarified by the user)
**To be clear about the check above:** it's about **the specific pull request**. Each PR must document itself, not just touch some docs.

- **Its own entry.** Every PR adds a document for that PR: `docs/changes/PR-<number>-<short-name>.md`, or an entry in `CHANGELOG.md` that names `#<number>`. The `pr-docs` job looks for an entry that matches this PR's own number. An entry for another PR, or no entry at all, fails.
- **What the entry has to say:**
  - what this PR changes, and why;
  - the files and areas it touches;
  - how it was tested, naming the tests added or changed in this PR;
  - any new decision, with a link to its ADR;
  - the ticket or issue it closes.
- **It must match the diff.** Every top-level area the PR changes (for example `testbed/commands.py` or `model_types/vla/`) is named in the entry. Every test file the PR adds is listed. A changed file that isn't mentioned fails the check, with a list of what's missing.
- **The PR body links to the entry,** so reviewers can find it.
- **`no-docs-needed`** is still allowed for trivial PRs, but the PR still needs a one-line entry giving the reason.

The script's own tests cover these cases:
- an entry for the right PR number passes;
- a missing entry fails;
- an entry for the wrong PR number fails;
- an entry that leaves out a changed area fails;
- an entry that leaves out a new test file fails.

### Documentation contents, based on Matt Pocock's skills
**What a pull request's documentation must contain, based on Matt Pocock's skills** (`pr`, `domain-modeling`, `to-tickets`). This replaces the free-form entry described above.

**1. The pull request body follows the `pr` skill's template.** CI checks that each section is there and filled in:
- `## Summary`: at least one visual of the change. Any of these counts: pseudocode, a call tree, a file tree, a component tree, a Mermaid diagram, or a `diff` sketch. A fenced block is required, not prose alone. Brief, with no preamble.
- `## Evidence`: a **Before** and an **After**. Each is a test run, console output or screenshot, and at least one names a test this pull request adds or changes.
- `## Merge Danger`: `**Door:** one-way` or `two-way`, and `**Blast Radius:** <one word>`. A one-way door also needs a description of what can't be undone.
- Wording comes from `GLOSSARY.md`, per the skill. This one can't be fully checked by CI; see the open questions below.

**2. Domain docs (`domain-modeling`):**
- If the pull request introduces or renames a domain term, `GLOSSARY.md` must change in the same pull request. The glossary holds no implementation details.
- If it records a decision that is **hard to reverse, surprising without context, and the result of a real trade-off**, all three, a new `docs/adr/NNNN-*.md` is added. A one-way door in Merge Danger requires either an ADR or a stated reason why none is needed.

**3. Ticket link (`to-tickets` / `implement`):** the body names the issue or local ticket it implements, and the ticket's checklist items covered here are ticked.

**4. The per-PR record:** the entry from the earlier comment becomes a copy of this body, saved as `docs/changes/PR-<number>.md`, so the repo keeps it. It must still name the changed areas and the new test files.

**Open questions, to settle when this ticket is grilled:**
- How CI tells whether a pull request "introduces a domain term" or "makes a hard-to-reverse decision". Options:
  - keyword and path rules, for example a new manifest field or a new process protocol;
  - an author checkbox (`- [ ] new term`, `- [ ] new decision`);
  - an LLM reviewer step, which would need an API key in CI secrets.
- Whether the glossary wording rule is enforced, or only advised.
- Whether the per-PR record is a separate file or just the PR body. The body alone is lost if GitHub is left behind.
- How strict to be with the `no-docs-needed` label.
