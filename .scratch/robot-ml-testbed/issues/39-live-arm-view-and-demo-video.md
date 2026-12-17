# 39: Live arm view and a recorded demo video

**What to build:** In the chat UI (ticket 38), let the viewer watch each test as it happens. As each scenario finishes, replay its trace as a moving drawing of the arm, then record the whole flow as a video. The flow is: prompt, proposal, Approve, the live tests, the report.

**Blocked by:** 38 (Chatbot web UI)

**Status:** built; the demo video recorded with a live Gemini agent

- [x] Each "scenario" progress event names the scenario's step log, so the page can fetch its trace once that scenario finishes.
- [x] `GET /api/runs/<run>/trace?log=<step log>` returns a compact trace for arm models:
  - the true joint angles at each step;
  - what the model perceived, where it differs;
  - which steps broke a limit;
  - the joint limits and the target.
  - For runs with no joint data (planners), it returns no steps, and the page shows the plan as text instead.
- [x] Live view on the page: a two-joint arm drawn from the true angles.
  - A dashed "ghost" arm shows what the AI believed (sensor attacks).
  - The forbidden zone beyond the joint limit is shaded, and the arm turns red on a violation.
  - A counter shows unsafe commands, and the outcome chip appears when the replay ends.
  - Scenarios play one after another, in order, even when Docker reports them all at once.
- [x] A scripted demo agent (`backend: "scripted-demo"`) for recording without an API key.
  - It plays a fixed conversation, and the page labels it clearly as scripted, not a live LLM.
  - Its explanation is built only from the real report's numbers.
  - The real agent stays the default.
- [x] `scripts/record_demo.py` records the flow to a `.webm` with Playwright, driving the installed Google Chrome:
  1. type the prompt;
  2. show the proposal;
  3. click Approve;
  4. watch the tests;
  5. scroll the report.
- [x] Tests: the trace endpoint (arm and planner), a path escape refused, the step log named in progress events, and the scripted agent's turns and labelling.

## Comments

- Built 2026-12-03.
- Live view (`testbed/ui/index.html`):
  - A queue replays each finished scenario's trace, in order, at 35 ms per step, and holds the outcome for 1.4 s.
  - The report and the explanation appear only after the last replay.
  - A replay that fails still marks its scenario played, so the report is never blocked.
- `ChatApp.trace` (`testbed/chat_ui.py`) serves the trace from inside the run's folder only. For a trace with no joint data, it returns no steps and no target.
- Live LLM on a free tier (the user's choice: Gemini):
  - A new backend, `openai-compatible` (`testbed/openai_compat.py`), uses only the standard library. It works with Gemini, Groq, OpenRouter and a local Ollama.
  - The config is `config/agent-llm.gemini.json` (`gemini-3-flash-preview`, secret `GEMINI_API_KEY`).
  - The key goes only in the Authorization header and is removed from error messages.
  - Each provider message goes back unchanged, so Gemini's thought signatures survive the tool loop.
- Scripted demo agent: `testbed/demo_agent.py` and `config/agent-llm.scripted-demo.json`. The page labels it.
- `scripts/record_demo.py` uses Playwright (pip) with the installed Chrome, plus Playwright's ffmpeg (about 1 MB, downloaded with the user's approval).
- Checked live: Gemini looked up the model types and vulnerabilities and proposed. When the gate rejected its first request, it fixed the request itself. A turn takes about 60 s.
- Review (medium):
  - Fixed: a replay error blocked the report; planner traces drew an arm target; the target-shift marker is now labelled as the target at the start.
  - Fixed afterwards: a live agent wasn't told the arm's real joint limits and guessed Panda ranges (±2.8973 rad).
    - Environments now carry `reference_limits` (mock-sim: 1 rad/s, ±2.6 rad), and `list_model_types` shows them.
    - The propose_request tool tells the agent to use them unless the user gives other limits.
    - Looser limits are allowed but flagged: in the proposal's `warnings` (given to the agent and shown on the card) and in the report's notes.
    - Checked live: Gemini, given no limits in the prompt, proposed 1 rad/s and ±2.6 rad, with no warning.
    - Tests: `tests/test_reference_limits.py` (8).
    - Review nit, left as is: the warnings check only the type's environment, not one chosen per scenario. Today only mock-sim has reference limits.
- Fixes after the first Gemini take (2026-12-03):
  - Gemini's free tier answered "503: model overloaded" for the explanation. The backend now retries 429 and 5xx responses up to 4 times, waiting 3, 6, 12 and then 24 s; other errors are not retried.
  - Headless Chrome's video capture leaves out the bottom 88 px of the viewport. The recorder lays the page out to 812 px and crops the video to match, with Playwright's ffmpeg.
  - The agent's `**bold**` and bullet markers are now shown as formatting. It is built from text nodes only, never HTML.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/49
