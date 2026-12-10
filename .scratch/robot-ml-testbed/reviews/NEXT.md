# Remote-machines review loop: where it stands (paused 2026-12-10, 18:15)

Integration branch: `feat/remote-machines`. Fixed point for reviews: 48a3aec. Code under test: 3527c85
(later commits only add review notes). Last full suite on this code: 666 passed, 2 skipped.
Nothing has been pushed. Never push, never touch main.

## Done
- Tickets 40–46 implemented and merged.
- Round 1: four reviews, triage, fixers A/B/C, all merged (round1/).
- Round 2 reviews written: round2/STANDARDS.md, round2/SPEC.md (85/88 stories), round2/BUGHUNT.md (9 bugs, repros in round2/scratch/).
- Round 2 triage drafted: round2/TRIAGE.md (fixer D = remote runs, fixer E = security; judgement and for-the-user lists).
- User decision: approved commands get a remote time limit, card shows the exact wrapped line (round2/USER_DECISIONS.md).

## In progress: round 2 test examiner (stopped for the pause, third time)
Saved results: round2/results_final.jsonl — 104 mutations run: 57 caught, 2 caught by hang, 45 MISSED
(NOT yet re-verified; some may be equivalent mutants). Earlier partial results: round2/results0-3.jsonl, round2/resume/res0-3.jsonl.
Tools and mutation lists: round2/final/ (drive.py, mutations_final.py, mutations_verify.py, results_verify.jsonl), round2/tools/, round2/resume/.
Missed mutations are in: chat_ui, commands, environment_process, frames, machines, model_process, processes,
remote_job, remote_read, remote_runs, request, run_interview, secrets.
TESTEXAM.md was NOT written yet.

## Next, in this order (the user wants the examiner first; do not stop it without asking)
1. Resume the test examiner: do NOT rerun mutations already in results_final.jsonl; re-verify each of the 45 MISSED
   (equivalent or real?), finish the acceptance-criteria-to-test map for tickets 40–46, run the flaky check
   (test_remote_security, test_command_safety, test_proposal_safety, test_process_limits, test_remote_runs_ui x3),
   and write round2/TESTEXAM.md.
   Note: when the examiner was stopped, processes from test_cancel_run_asks_for_confirmation... (fake_slurm.py,
   testbed.remote_job, model_wrapper.py) were still alive after their pytest parent — check whether that test
   (or Cancel run itself) leaves the job's processes behind.
   Scratch git worktrees at 3527c85 exist under the session scratchpad (round2/scratch/repo, repoB..repoG);
   if they are gone, run `git worktree prune` and make new ones.
2. Add real missed mutations to round2/TRIAGE.md under "test gaps", assigned to fixer D or E by file.
3. Run fixers D and E (test-first), merge into feat/remote-machines, full suite, commit.
4. Round 3 with fresh reviewers; stop after two clean rounds in a row (max 3 fix rounds).
5. Then: update tickets 40–46, UI hand-check, ticket 47 (YOLO as a VLA), ticket 48 (Docker fake server + demo video).

Do NOT start tickets 49 (drop-in plugins) or 50 (multi-team): the user said "dont do tickets 49 and 50 yet"; both need grilling first.

Repros run with: PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python -m pytest -q -p no:cacheprovider .scratch/robot-ml-testbed/reviews/round2/scratch/<file>

## Test-run rule for the rest of the review loop (user, 2026-12-10)
- Fixers run only the test files related to their change while working, and the full suite once, just before they report done.
- The lead runs the full suite once after each merge.
- A flaky failure is re-run alone, never by re-running the whole suite.
- Always with `DOCKER_HOST=unix:///nonexistent/docker.sock`. pytest-xdist is installed (user approved 2026-12-10); use `pytest -n auto`. At 9d4fe60 it gives 720 passed, 4 skipped in ~95 s, the same result as a serial run.

## Overnight instruction (relayed from the side chat, 2026-12-10 ~23:30)
User: "i am going to sleep, continue until the video demo in the process, if things need to be allowed once, allow them".
Plan: finish round 3 (review, triage, fix round 3 = last allowed), final checks, update tickets 40–46, UI hand-check in the preview, then ticket 48 (Docker fake server + recorded demo video). Ticket 47 is the user's own; 49–51 stay unstarted.
Standing rules hold: nothing pushed, nothing to main, no secrets read, no desktop-app driving, nothing posted. Big new downloads not discussed wait for the user.

### One-off steps taken on the user's behalf overnight
- Ticket 48 image build: apt openssh-server and pip numpy inside the fake-server image (exact list added when the implementer reports).
- A test-only SSH key for the fake server, under ~/.config/robot-ml-testbed/fake-server/ (not your own ~/.ssh).

### Ticket 47 added overnight (user, via side chat: "do ticket 47 too i want the video demo recorderd by you")
- Branch feat/47-yolo-vla. Approved downloads: the ultralytics pip package (with the dependencies pip requires, e.g. torch; exact list added when the implementer reports) and yolov8n.pt (~6 MB, in models/, not committed).
- Licence: ultralytics is AGPL-3.0.
- Agent for the 47 video changed (user: "please use haiku or sonnet without an api key"): a new "claude-cli" LLM backend that runs the local Claude Code CLI with your existing login. There is no API key, and it uses your Claude plan's usage. Config: config/agent-llm.claude-cli.json (haiku first, sonnet if haiku can't follow the tool-call format; which one was used is noted when recorded). ChatGPT and OPENAI_API_KEY were dropped, so there is no key to remove.

### Decisions I made overnight that the user should check
- Round 3 bug R3-01/R3-02 (a hostile model overwriting its own result/status files in its run folder): no sandbox added. Fixed only the robustness side (bad files never crash the run or leave the job running). Whether to sandbox the model (other user / container) is your call. See reviews/round3/TRIAGE.md.
- Ticket 48 was started in parallel, then stopped at your request before it changed anything. Branch feat/48-fake-server-demo stays. Since ticket 47 (YOLO) is yours, the video uses an existing VLA-type model from the repo as a stand-in, swappable by config. The agent in the video is the labelled scripted demo agent; your API key is not used overnight.
- Ticket 48 base image: the python:3.12-slim-bookworm already on this Mac, instead of downloading python:3.11-slim.
- Started fix round 3 (fixers F and G) before the test examiner finished, to use the night; its missed mutations go to a small follow-up fixer.

## Order changed (user, via side chat ~00:00: "cap it yes, also drop the start of tickets 47 to 48 it should only run after 40-46 are done after the third round finishes")
1. Fix round 3 (fixers F and G, plus the examiner's follow-up) is merged and the full suite passes.
2. Tickets 40–46 are updated and closed as done, with the UI hand-check.
3. Only then ticket 48, then ticket 47 (YOLO + claude-cli agent + video).
The 47 and 48 agents were stopped. Neither had committed or downloaded anything (no ultralytics, no weights, no image or container); their branches are kept.
Test parallelism is capped at `pytest -n 4` while more than one agent runs tests; `-n auto` is fine again when only one does.
