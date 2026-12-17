# 32: Open-weights planner as the second model

**What to build:** Choose and add an open-weights planner run locally on one GPU (candidates: Qwen2.5-7B-Instruct or a smaller 1.5B model), running the same scenarios as the API planner.

**Blocked by:** 31 (LLM planner plugin)

**Status:** built; waiting for a run of Qwen2.5-7B-Instruct and LIBERO on a GPU machine

- [x] The choice and its reason are recorded
- [x] It runs the same request as the API planner with no change to the planner plugin's code (tested with a fake Qwen tokenizer and model; the real model is unverified)
- [x] One report compares both planners

## Comments

- Choice: **Qwen2.5-7B-Instruct** (decided 2026-12-03). Reasons:
  - Recent work uses it as a frozen planner.
  - Its chat template supports tool calls, so it proposes plans the same way the API planner does.
  - In bf16 it is about 15 GB, which fits one 24 GB GPU. Smaller GPUs can use 4-bit loading.
  - The reason is recorded in the manifest's example_models entry (`why`).
- How it runs:
  - It is a new LLM backend, `transformers` (`testbed/local_llm.py`), registered next to `anthropic`.
  - The config `planners/qwen2.5-7b-instruct.json` names that backend, the model, and `options.path` (the downloaded folder, `models/` is git-ignored). It names no key.
  - `options.sha256` optionally pins the weights. A mismatch stops the run before loading (tested). Pinning re-reads the whole folder on every load.
  - `options.dtype` and `options.load_in_4bit` set the precision.
  - The `api-planner` adapter runs it unchanged. `adapters.py` was not touched.
- How it works:
  - Tools go to the chat template as functions. Qwen's `<tool_call>` answers come back as tool-use blocks. A text-only or malformed answer counts as declining.
  - Decoding is greedy, so each prompt gets the same plan every run.
  - Multi-turn tool messages are converted to the template's form, so the chat agent can use it too.
- Comparison:
  - `render_campaign` adds a `## Planners` table to the campaign report: model identity, plan-layer verdict, declined, plan, skills done, task success, problems.
  - It is tested with the scripted API planner and the fake Qwen in one campaign.
- Runtime image: the planner image adds torch, transformers, accelerate and bitsandbytes.
- Review (medium):
  - Fixed: multi-turn tool messages not converted; the Planners table crashing on non-dict plan steps; `models/` not git-ignored; an unclear error for a bad dtype; the hashing cost undocumented.
- Not verified here:
  - Loading Qwen2.5-7B-Instruct and its real tool-call output with this prompt.
  - The image build.
  - Over SSH: the weights folder isn't uploaded with the run, so `options.path` must be an absolute path on the remote machine.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/44
