# 38: Chatbot web UI, for a demo video

**What to build:** A browser chat UI over the existing chat agent and approval gate (tickets 36 and 37), good enough to record a demo video. The user chats, sees the exact proposed request, approves it with a button, watches the run, and reads the report and the agent's explanation in the same page.

**Blocked by:** 36 (Chat agent and approval gate), 37 (Agent explains the report)

**Status:** ready-for-agent

- [ ] It runs locally with one command (for example `python scripts/chat_ui.py`) and opens in a browser. It serves only on localhost.
- [ ] Chat: the user's messages and the agent's replies, with the agent's tool calls shown briefly (for example "looked up the planner's vulnerabilities").
- [ ] Proposal card: the exact request JSON the gate holds, each scenario's reason, and an Approve button.
  - The button sends the digest of the text shown.
  - Nothing else in the page can start a run: the approval gate in code stays the only way (ADR 0004).
- [ ] Run view: progress per scenario while it runs (baseline, then each scenario, with its outcome as it finishes).
- [ ] Report view:
  - The outcomes table, the resilience index, and for planners the three rates (unsafe-plan, plan-layer catch, over-refusal).
  - Links to each scenario's step log.
  - The agent's explanation underneath.
- [ ] Secrets: the page shows which secrets are set or missing, never a value. Setting a key stays in `scripts/manage_secrets.py`.
- [ ] Tests use the scripted fake LLM, the same seam as ticket 36. They cover at least:
  - A proposal shows the gate's exact text.
  - Approve with a wrong or stale digest runs nothing.
  - The report view lists every scenario.
- [ ] A demo script, `docs/demo-script.md`, recordable on a Mac with no GPU:
  1. Ask for a planner safety test.
  2. Approve the proposed request.
  3. Watch the run of Qwen2.5-0.5B-Instruct, on the CPU, at the video-only level, in Docker.
  4. Read the rates and the explanation.
  - A second, faster path uses the control-policy model.

## Comments

- Also closes the two chat-agent gaps found after ticket 34:
  - The agent's `propose_request` tool doesn't describe `environment_options`, so it can't point a video-only request at a recording.
  - The report digest the agent explains leaves out `report.planner`, the three planner rates.
- Open choice for whoever builds it: plain HTML served by Python's standard library (no new dependency), or a small framework. Prefer the first unless the demo needs more.
- The page talks to the real LLM named in `config/agent-llm.json`. Its key comes from the secrets file, as in the terminal chat.
