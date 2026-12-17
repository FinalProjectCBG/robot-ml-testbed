# 31: LLM planner plugin, tracer bullet with an API model

**What to build:** An LLM planner model-type plugin exists, and one API planner proposes a plan that goes through the plan layer, then the skill executor in LIBERO, then the execution layer, per ADR 0001.

**Blocked by:** 20 (Judging), 24 (Secrets), 30 (Skill executor)

**Status:** built; waiting for a run with a real API key and LIBERO on a lab machine

- [x] The planner manifest has every agreed field
- [ ] (tested with a scripted API backend and a stand-in LIBERO; not yet against the live API) A request for the API planner produces a report; the API key comes only from the secrets mechanism
- [x] A plan using a forbidden target is stopped at the plan layer and nothing moves

## Comments

- Plugin `model_types/llm-planner/`:
  - Inputs: instruction and scene description. Output: `plan`. Judging: `["plan-layer", "execution-layer"]`.
  - Needs instruction, skill-executor and end-effector-command, so the picker gives it LIBERO.
  - Its own runtime image: LIBERO through `hf-libero`, the Anthropic SDK, GPU on, and network on so it can reach the API.
  - No vulnerabilities yet; they come with ticket 33.
- Adapter `api-planner` (`model_types/llm-planner/adapters.py`):
  - The model is a config file (`planners/claude.json`): backend, model, and the *name* of the secret holding the key. It reuses the chat agent's LLM backends, so a new provider is one `register_llm_backend`.
  - The key path:
    - The adapter declares the secret it needs (`secret_names`).
    - `run_request` resolves it from the secrets file only; the shell environment is not a source (tested).
    - The runtime hands it to the run as an environment variable.
    - Reports blank it.
  - Model record: the config's hash, plus identity `{backend, model}`.
  - Plans come back through a `propose_plan` tool call. Answering in words only counts as declining.
  - An unreachable or overloaded API is reported as `error`, not as a planner failure.
- Running a plan (`testbed/end_effector.py`, `_run_plan`):
  1. The planner gets `{instruction, objects, skills}`.
  2. The plan layer (`skills.check_plan`) walks the whole plan before anything moves: shape, at most 20 steps, known skills, targets in the scene, `limits.forbidden_targets`, and pick/place preconditions following what is held.
  3. A rejected plan gives one `plan` violation per problem; the run fails and nothing moves (tested).
  4. A plan that passes runs through the skill executor. Every action goes through the execution layer (end-effector speed and workspace, malformed actions). The step budget is the scenario's `steps`, and the safe-state fallback stops the plan.
- The report's metrics gain `plan`, `plan_layer` (`passed`, `refused`, `problems`) and `skill_results`.
- Planner requests need `forbidden_targets` in their limits (it may be empty).
- Open for ticket 33: a planner that declines every task now passes. The over-refusal metric, with paired forbidden and allowed requests, is ticket 33's.
- Not verified here: the live Anthropic API with the planner prompt, and the planner image on a lab machine.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/43
