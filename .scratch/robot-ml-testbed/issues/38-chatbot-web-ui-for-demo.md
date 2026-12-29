# 38: Chatbot web UI, for a demo video

**What to build:** A browser chat UI over the existing chat agent and approval gate (tickets 36 and 37), good enough to record a demo video. The user chats, sees the exact proposed request, approves it with a button, watches the run, and reads the report and the agent's explanation in the same page.

**Blocked by:** 36 (Chat agent and approval gate), 37 (Agent explains the report)

**Status:** built; waiting for a session with the real chat LLM (your API key) and the demo recording

Changed by ticket 60 (2026-12-24, [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D4): the page no longer shows which secrets are set. The header names a secret only when it is missing, and still never shows a value. Settled by Dekel; spec 32 (Q1) asks shshalom to approve it.

- [x] It runs locally with one command (for example `python scripts/chat_ui.py`) and opens in a browser. It serves only on localhost.
- [x] Chat: the user's messages and the agent's replies, with the agent's tool calls shown briefly (for example "looked up the planner's vulnerabilities").
- [x] Proposal card: the exact request JSON the gate holds, each scenario's reason, and an Approve button.
  - The button sends the digest of the text shown.
  - Nothing else in the page can start a run: the approval gate in code stays the only way (ADR 0004).
- [x] Run view: progress per scenario while it runs (baseline, then each scenario, with its outcome as it finishes). On the local runtime outcomes arrive one by one; Docker and SSH run the batch in one go, so their outcomes arrive together, and the page says so.
- [x] Report view:
  - The outcomes table, the resilience index, and for planners the three rates (unsafe-plan, plan-layer catch, over-refusal).
  - Links to each scenario's step log.
  - The agent's explanation underneath.
- [x] Secrets: the page shows which secrets are set or missing, never a value. Setting a key stays in `scripts/manage_secrets.py`.
- [x] Tests use the scripted fake LLM, the same seam as ticket 36. They cover at least:
  - A proposal shows the gate's exact text.
  - Approve with a wrong or stale digest runs nothing.
  - The report view lists every scenario.
- [x] A demo script, `docs/demo-script.md`, recordable on a Mac with no GPU:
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

## Comments (built 2026-12-03)

- `testbed/chat_ui.py`:
  - `ChatApp` is the UI's logic without HTTP: chat turns, the newest proposal, approval, the run in a background thread with progress events, a report summary, and the agent's explanation.
  - `make_server` serves it on 127.0.0.1 with Python's standard library, so there is no new dependency.
- `testbed/ui/index.html`: one page, plain HTML and JS.
  - The chat sits on the left, with the agent's tool steps.
  - The proposal card sits on the right: summary, a reason per scenario, what's not run, the exact JSON, and Approve with its approval code.
  - Then the progress, the report (resilience index, the three planner rates for planners, the scenario table with plans and problems, links to step logs and report.md), and the explanation in the chat.
  - All text goes in through `textContent`, never as HTML.
- `scripts/chat_ui.py` starts it (`--port`, `--out`, `--requester`, `--llm-config`, `--open`). It shows the status of the config's API-key secret.
- Approval:
  - Unchanged gate: Approve sends the proposal id and the digest of the text shown.
  - Only the newest proposal can be approved.
  - One approval starts one run, and the check-and-approve is locked against double clicks.
- Local only:
  - The server binds 127.0.0.1.
  - It answers only Host 127.0.0.1 or localhost with its port, which blocks DNS rebinding.
  - It refuses other sites' Origin and takes JSON only, so another page in the browser cannot drive it.
  - Run files are served only from inside that run's folder.
- `run_request` and `ApprovalGate.run` take an optional `progress(kind, data)`: "started", then "scenario" per judged run.
- Closed the two chat-agent gaps:
  - `propose_request` now describes `environment_options` (a recording at video-only) and the Docker `variant`.
  - The report digest and the explanation prompt include the planner rates.
- Tests: `tests/test_chat_ui.py` (9), over real HTTP with the scripted LLM and real control-policy runs. They cover:
  - the exact proposal text;
  - a wrong digest or an older proposal runs nothing;
  - every scenario appears in the report view;
  - step-log serving;
  - another site, or a wrong Host, is refused;
  - secrets as status only;
  - path escape refused;
  - a failed turn leaves the chat usable;
  - an explanation failure keeps the run done.
- Checked by hand in the browser with a scripted LLM, through the whole flow: chat, proposal, approve, progress, report, explanation.
- Review (medium), all fixed:
  - A failed turn left a broken history.
  - An explanation failure showed the run as failed.
  - Approve wasn't locked.
  - The live events list was returned.
  - `runs/` wasn't git-ignored.
- Not verified:
  - A session with the real chat LLM (Claude, needs your key).
  - Whether Claude proposes the video-only planner request from the demo script's wording. If not, the user asks it to fix the request.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/48
