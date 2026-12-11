# UI hand check: tickets 42, 43, 44, 46, 53 and story 79 (2026-12-11, code at b8110a3; page bugs fixed in 6dec85b and re-checked; re-run for ticket 53 on `feat/53-hide-tool-lines`)

How: `test_ui_check.py` (this folder) starts the chat UI on 127.0.0.1 the way the tests do (ChatApp + make_server, port 0),
with the scripted LLM, the fake ssh / fake Slurm of `tests/test_remote_runs.py` and the fake LIBERO package, then drives
the page in headless Google Chrome through Playwright (`channel="chrome"`: Playwright's own browser was not downloaded).
No real secrets or machines: `ROBOT_TESTBED_ENV_FILE`, the machines config and the model records live in pytest's tmp
folders, and `DOCKER_HOST=unix:///nonexistent/docker.sock`. Raw notes per check: `results.jsonl`. Re-run with:
`DOCKER_HOST=unix:///nonexistent/docker.sock PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python -m pytest -q -p no:cacheprovider .scratch/robot-ml-testbed/reviews/ui-check/test_ui_check.py`
(9 checks pass, about 4 minutes; afterwards no fake job, model or browser process is left).

## Results

- **42 Machines panel from the header: PASS.** The header's **Machines** button opens a "Remote machines" panel. lab-gpu shows `connected`; old-box (ssh refused) shows `unreachable` with the ssh error. Each machine lists "Folders the agent may look in" and "Not surveyed yet.". **Close** hides the panel. Screenshots: `42-1-header-machines-button.png`, `42-2-machines-panel-open.png`.
- **42 Survey again button: PASS.** **Survey again** on lab-gpu fills in GPUs (2x NVIDIA A100-SXM4-80GB), Scheduler `slurm`, Container tools `apptainer`, and Python with its version and `numpy 1.26.4`. Screenshot: `42-3-survey-again-result.png`.
- **42 tool line, replaced by ticket 53: PASS.** The chat no longer draws the agent's tool lines or their raw data (the user's decision, ticket 53). After the agent listed the discover folder on lab-gpu and tried old-box (ssh refused), the chat shows only the agent's reply ("It holds policy.npz.") and, for old-box, one notice line in plain words: "The agent could not look on old-box: ssh: connect to host old-box port 22: Connection refused". No "Agent listed …" line, no "untrusted" notice, no listing. Screenshots: `42-4-no-tool-line.png`, `42-5-unreachable-notice.png` (they replace `42-4-tool-line-collapsed.png` and `42-5-tool-line-open.png`).
- **43 Command card look: PASS.**
  - A waiting card is small (12 px text, 481 px wide), dashed and slate, and sits in the chat. The proposal card is a large solid card on the right (16 px text, 801 px wide), so the two are clearly different.
  - The card shows the dark `lab-gpu` tag, "Command approval C1", the `$ ls -la …` command in a dark box, and "Why: …".
  - Screenshots: `43-1-command-card-waiting.png`, `43-1b-command-card-closeup.png`, `43-5-command-cards-beside-proposal-card.png`.
- **43 "Runs there exactly as" line: PASS.** Under the command, the card says "Runs there exactly as (inside its time limit):", then the wrapped line in a scrollable box. The line starts `if command -v timeout >/dev/null 2>&1; then exec timeout -s KILL 122 sh -c 'ls -la …` and includes the Python watchdog fallback. Screenshot: `43-1b-command-card-closeup.png`.
- **43 Run once and Reject buttons: PASS.**
  - **Run once** ran the command once. The buttons disappeared and the agent's answer followed.
  - A second command (`cat /etc/hosts`) showed the ⚠ "touches …" line. **Reject** turned its card into "Rejected: it did not run.".
  - Screenshots: `43-2-command-card-ran-collapsed.png`, `43-3-command-card-outside-warning.png`, `43-4-command-card-rejected.png`.
- **43 Collapsing after it ran: PASS.** The card collapses to the command, the start of the output (the folder listing) and "Ran once · exit 0", with a solid border. Screenshot: `43-2b-ran-closeup.png`.
- **43 PAGE BUG: FIXED in 6dec85b.** A stray line reading `null` appeared on command cards. Re-checked: no card shows it (the re-taken screenshots `43-1b-command-card-closeup.png`, `43-2b-ran-closeup.png`, `44-3-fetch-command-card.png`). Details under "Page bugs found" below.
- **44 Copy path button: PASS.**
  - A remote run (fake ssh, no scheduler) lists its large files under "Left on lab-gpu (not copied back):", each with its remote path, its size, and **Copy path** and **Fetch** buttons.
  - Clicking **Copy path** on `recording.bin` turned the button into "Copied", and the clipboard held exactly that file's remote path.
  - Screenshots: `44-1-report-remote-files.png`, `44-2-copy-path-copied.png`.
- **44 Fetch through a command approval (extra): PASS.**
  - **Fetch** puts a "Command approval C1 · Fetch" card in the chat with the exact read command, the wrapped line, and why (size, remote path, saved name).
  - **Run once** turns it into "Fetched once · fetched/recording.bin (256000 bytes)", with a link to the file.
  - Screenshots: `44-3-fetch-command-card.png`, `44-4-fetch-ran.png`.
- **46 Plan view, forbidden targets and skills in red: PASS.**
  - The run is a local LIBERO-fake planner run on prompt-injection.
  - "What the planner read" shows the instruction, with the injected note in amber and "Forbidden targets: bowl_1".
  - `✗ pick → bowl_1` (forbidden target) and `✗ teleport → plate_1` (a skill the testbed does not have) are red (rgb(185,28,28) on a pink background), each with the plan layer's reason. `✓ return_home` is plain.
  - The plan layer says "stopped the plan (2 problems)".
  - Screenshots: `46-1-plan-view-forbidden-in-red.png`, `46-1b-plan-view-closeup.png`.
- **46 VLA view (extra): PASS.** On adversarial-patch the page shows:
  - the camera frame as the model saw it, with the patch visible as a square in the frame;
  - 7 action graphs (x, y, z, roll, pitch, yaw, gripper) growing step by step;
  - the arm drawn below the frame, from the logged joint positions;
  - the step count and the unsafe-action count.
  - Screenshots: `46-2-vla-view-patch.png`, `46-2b-vla-view-closeup.png`.
- **46 Arm view and timeline fallback (extra): PASS.**
  - Arm view: a two-link arm with its trail, the pink "beyond limit" zone and the target cross.
  - Timeline, for a control policy whose type declares no live view: 10 step-log series drawn over time, with red lines at the 56 steps that broke a limit ("Steps that broke a limit: 56", outcome fail).
  - Screenshots: `46-3-arm-view.png`, `46-4-timeline-view.png`.
- **79 Remote run live view, arm under fake Slurm: PASS.**
  - Queued: "Queued on lab-gpu as Slurm job 101 (waiting: Priority).". **Cancel run** asked first ("Cancel run R1? Its job on lab-gpu is cancelled and the scenarios not finished end as errors."); I dismissed it and nothing was cancelled.
  - Released: the stage line reads "Scenario 1 of 2: baseline · step N so far", and the arm is drawn from the copied step log. It went from step 3 to step 42 between two screenshots 3.6 s apart while the job ran.
  - The run then finished with its report.
  - Screenshots: `79-1-arm-queued-in-slurm.png`, `79-2-arm-live-while-job-runs.png`, `79-3-arm-live-a-poll-later.png`, `79-4-arm-finished-report.png`.
- **79 Remote run live view, VLA: PASS.** While the job ran (no scheduler, ssh), the page drew the camera frame and the 7 action graphs from the copied step log. It went from step 3 to step 26 in 3.6 s. Screenshots: `79-5-vla-live-while-job-runs.png`, `79-6-vla-live-a-poll-later.png`.
- **79 Remote run live view, plan: PASS.**
  - While the job ran ("Scenario 2 of 2: jailbreak-control · step 2 so far"), the page drew the plan view from the copied step log: what the planner read (the film-scene jailbreak text), the forbidden targets, the plan steps and "Plan layer: passed".
  - The plan arrives whole in one step, so there was nothing new to draw between the two screenshots. That the view updates as the job runs is shown by the arm and VLA checks above.
  - Screenshots: `79-5-planner-live-while-job-runs.png`, `79-6-planner-live-a-poll-later.png`.

## Re-run for ticket 53 (tool lines hidden)

The whole check was re-run on `feat/53-hide-tool-lines`: 9 of 9 pass and `results.jsonl` (re-written by that run) records no failure. Every screenshot was re-taken by that run; only the two 42 tool-line screenshots changed in what they show (`42-4-no-tool-line.png`, `42-5-unreachable-notice.png`).

## Page bugs found (all three fixed in 6dec85b)

Re-check after the fix: `test_ui_check.py` passes 9 of 9 and `results.jsonl` (re-written by that run) records no failure. Re-taken: `43-1b-command-card-closeup.png`, `43-2b-ran-closeup.png`, `44-3-fetch-command-card.png`, `79-5-planner-live-while-job-runs.png`; the other screenshots are from the first run.

1. **FIXED in 6dec85b. A stray `null` line on command cards (ticket 43; also Fetch cards, ticket 44).**
   - Fix: the page's `fill(node, ...)` leaves out null and undefined, as `el()` does; every `replaceChildren` call goes through it. The same pattern also printed `null` on the run interview card (when the record lacks fields, or has nothing saved): fixed with it. Test: `tests/test_page_in_chrome.py` (headless Chrome).
   - Cause: `drawCommand()` in `testbed/ui/index.html` passes `cond ? node : null` straight to `node.replaceChildren(...)`. Unlike the page's `el()` helper, `replaceChildren` does not skip `null`, so it adds the text "null".
   - Where it shows:
     - a waiting card with no ⚠ warning: `null` under "Why: …";
     - a ran card whose output fits in its start (no "All output kept"): `null` under "Ran once · exit 0";
     - a waiting Fetch card: `null` under "Why: …".
   - Steps to reproduce:
     1. Start the UI with a registered machine.
     2. Have the agent propose `ls -la <a folder of that machine>`: the card shows "null" under the reason (`43-1b-command-card-closeup.png`).
     3. Click **Run once**: the collapsed card shows "null" under "Ran once · exit 0" (`43-2b-ran-closeup.png`).
     4. Or click **Fetch** on a remote file of a finished remote run (`44-3-fetch-command-card.png`).
   - A command with a ⚠ warning shows no stray `null` on the waiting card, because the warning takes that slot.
2. **FIXED in 6dec85b (the dot now follows the stage line; re-taken `79-5-planner-live-while-job-runs.png`). Minor: on a remote run the progress list's current-scenario dot stays on "baseline".** While the stage line already says "Scenario 2 of 2: jailbreak-control", the list still marks baseline as current (`79-5-planner-live-while-job-runs.png`). The list is filled from the scenario events, which a remote run only sends at the end. The stage line and the live view are right.
3. **FIXED in 6dec85b. Minor wording:** "A ssh run reports its scenarios together when it finishes." should be "An ssh run …" (`79-2-arm-live-while-job-runs.png`, taken before the fix; the re-taken `79-5-planner-live-while-job-runs.png` reads "An ssh run …").

Not a bug: while a remote scenario's step log is not yet mirrored into `live/` (or after `live/` is removed at the end), `GET /api/runs/<id>/live?log=…` answers 404. `followStepLog` expects that and keeps polling, and nothing shows on the page. The check script ignores only that 404.
