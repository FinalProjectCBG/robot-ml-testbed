# Working in this repo

Use the Matt Pocock skills for all work here. The project copies live in `.claude/skills/`, and the `mattpocock-skills` plugin is enabled in `.claude/settings.json`. Accept the plugin prompt when Claude Code asks.

## Required workflow
1. **Design first.** For any new feature or change of behaviour, grill the design (`grill-with-docs`, which runs `grilling` and `domain-modeling`) before writing code. Record terms in `GLOSSARY.md` and hard-to-reverse decisions as ADRs in `docs/adr/`.
2. **Spec, then tickets.** Save the agreed design as a spec (`to-spec`) in [`spec/`](spec/). Link it from [the index](spec/README.md). GitHub issues track tasks. Break each task into [local implementation tickets](.scratch/robot-ml-testbed/issues/) with acceptance criteria and dependencies (`to-tickets`). Link each ticket to its task.
3. **Build test-first.** Implement each ticket with `implement`, which uses `tdd`: one failing test at an agreed seam, then the least code that passes it. Never weaken a test to make it pass.
4. **Review before merging.** Review each change (`code-review`) and fix what it finds before it is merged.
5. **Merge through a pull request.** Every change reaches `main` through a pull request; nobody pushes to `main`. Fill in every section of [the template](.github/pull_request_template.md), or use the `no-docs-needed` label when no code folder changes. Never merge a pull request with a red check: GitHub can't block it here, so this rule does.

Small fixes (a typo, a one-line bug) may skip steps 1 and 2, but are still built test-first and still go through a pull request.

## Repo rules
- Use the words in `GLOSSARY.md`.
- Never read, print or commit secrets. They live only in the user's secrets file, set with `scripts/manage_secrets.py`.
- Tick a ticket's boxes in the pull request that does the work. Write `Closes #N` only when every ticket of that issue is finished, and `Refs #N` until then.
- Run the tests with `DOCKER_HOST=unix:///nonexistent/docker.sock .venv/bin/python -m pytest -q -n auto`.
