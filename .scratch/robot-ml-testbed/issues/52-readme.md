# 52: Add a README to the repo

**What to build:** The repo has no `README.md`. Someone opening it on GitHub sees a list of folders and nothing that says what the testbed is, how to run it, or where to read more. Add a top-level `README.md` that a new user or reviewer can follow from a fresh clone to a first report.

**GitHub:** https://github.com/shay7210/robot-ml-testbed/issues/31

**Blocked by:** nothing, but write it after tickets 40–46 are approved, so it describes the remote-machine features as they ship. Ticket 47 (YOLO + claude-cli backend) and 48 (demo video) can add their own lines later.

**Status:** open.

## Contents
- [ ] **What it is:** one paragraph. A model-agnostic testbed for the safety and security of robot ML models (perception, control, VLA). It runs the same tests in simulation and on hardware, and reports a resilience index. Name the threat scope: adversarial inputs, and backdoored or poisoned models. Network attacks and CVE scanning are out of scope.
- [ ] **How it works:** a short diagram or list. The chat agent proposes a test request, the user approves it (the gate in ADR 0004), and the testbed runs the baseline and fault scenarios and writes the report. Link each step to its ADR in `docs/adr/`.
- [ ] **Quick start:**
  - Python version, `pip install -r requirements.txt` (and `requirements-dev.txt` for tests);
  - start the chat UI (`scripts/chat_ui.py`, served on 127.0.0.1) or use the CLI (`scripts/chat.py`);
  - run the built-in demo end to end on `mock-sim`, with no key and no GPU needed;
  - where the report appears, and how to render it (`scripts/render_report.py`).
- [ ] **Choosing the chat agent's model:** the backends (anthropic, openai-compatible, local transformers, claude-cli, scripted-demo) and how to pick one with a `config/agent-llm.*.json` file. Say plainly that no key ships with the repo, that the author's own key is never a default, and that each user brings their own.
- [ ] **Secrets:** keys live only in the private secrets file (`~/.config/robot-testbed/.env`), set with `scripts/manage_secrets.py`. Never put them in the repo, a config file or the chat. `.env` files are git-ignored.
- [ ] **Remote machines:** how to add an SSH machine, what the agent may do there (read-only looks, approved commands, Slurm jobs), and the allowed-folders rule. Link ADRs 0005 and 0006.
- [ ] **Adding things:** short pointers for adding a model type (`model_types/`), a test plugin (fault), and a simulator. Note that the last two get easier once ticket 49 lands.
- [ ] **Repo map:** one line per top-level folder (`testbed/`, `model_types/`, `simulators/`, `scenarios/`, `requests/`, `scripts/`, `docker/`, `tests/`, `docs/`, `literature/`, `demo/`, `recordings/`, `deliverables/`).
- [ ] **Running the tests:** `pytest -n 4` (pytest-xdist), what the fake ssh and fake Slurm stand-ins cover, and which tests are slow or need Docker.
- [ ] **Glossary and decisions:** links to `GLOSSARY.md` and `docs/adr/`.
- [ ] **Status and license:** this is research and prototype code, the license (to be decided: the repo has none yet), and how to report issues.

## Rules
- [ ] Every command in the README is copy-pasteable and was actually run from a fresh clone before the ticket closes.
- [ ] Use the words in `GLOSSARY.md`, and link rather than repeat what the ADRs and the spec already say.
- [ ] No secrets, personal paths or internal hostnames.
- [ ] If ticket 51 (CI) lands first, add the CI badge, and the README update joins the PR documentation check.

## Open questions
- Which license, if any? It's the user's call, and the README only states it.
- Should the paper outline and literature folders be mentioned, or kept out of the public README?
- Should there be a short GIF or still from the demo video (ticket 48) at the top?
