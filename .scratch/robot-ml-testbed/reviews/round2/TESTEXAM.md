# Round 2 test examination (remote machines), finished 2026-12-10

Code examined: testbed/ and tests/ at 3527c85 (unchanged at aebb53a), in scratch worktrees, never in the integration checkout.
Raw data: `results_verify2.jsonl` (this run: 45 re-planted MISSED + 8 re-checked "catches"), `results_recheck_caught.jsonl`,
the earlier `results_final.jsonl` (104 mutations).

## How the re-verification was done

Each mutation was planted again and the **whole suite** was run (667 tests, no `-x`; only the real-Docker remote test
deselected, and `DOCKER_HOST` pointed at a missing socket so the Docker tests skip). Every test that failed was then
run **alone** with the mutation still planted (2 times, 4 for the re-check); a mutation counts as CAUGHT only if a test
failed in the full run and in every lone run. Two tests fail on unmutated code too (see Flaky tests), so a "catch"
through them alone is not counted.

The first attempt of this run used the old driver (`-x`, 7 runs in parallel): it called 4 of the first 4 mutations
"CAUGHT" through the timing-flaky Slurm/progress tests, so it was stopped and its records discarded
(kept apart in the scratchpad). It also showed that **the earlier CAUGHT results resting on those flaky tests are
not reliable**, so those 6 (plus N-A5/N-A6) were re-checked too.

## Totals (all saved results)

| | count |
|---|---|
| mutations in results_final.jsonl | 104 |
| CAUGHT (57 earlier - 4 that were only flaky catches + 2 MISSED found caught by the full suite) | **55** |
| CAUGHT-BY-HANG (not re-checked) | 2 |
| MISSED after re-verification | **47** |
| of which REAL GAP | **36** |
| of which EQUIVALENT | **11** |
| plus N-A5, N-A6 (MISSED in results0-3, then wrongly "caught" by a flaky test in final/results_verify.jsonl) | 2 REAL GAP |

Mutation score over the 104, equivalents removed: 57 / (104 - 11) = **61%** (55 caught + 2 hangs).

Changed verdicts: N-P4 and R1-R4 are CAUGHT (by tests outside the file set of the first run);
N-RR14, N-RU7, N-RR12, N-J1 were "CAUGHT" only through flaky tests and are MISSED (N-RR14 equivalent, three real gaps);
N-RU15 and X-J5 are confirmed CAUGHT. X-S2's "catch" in this run was the flaky time-limit test (it fails alone on
unmutated code 3/6 and passed 6/6 alone with the mutation), so it is MISSED.

## REAL GAP mutations (38)

| id | file:line | change | behaviour no test checks |
|---|---|---|---|
| N-A5 | testbed/agent.py:369 | `normpath(path).startswith(folder.rstrip("/") + "/")` -> `normpath(path).startswith(folder)` | an output folder that is a sibling with the same prefix (/data/models2 next to /data/models) is not listed as joining the allowed folders on the proposal |
| N-A6 | testbed/agent.py:377 | `f"approving would let the read-only tools look in: {blank_secrets(str(error))}") from None` -> `f"approving would let the read-only tools look in: {str(error)}") from None` | a secret value in the too_wide check's error is not blanked in the refusal the agent sees |
| N-U3 | testbed/chat_ui.py:48 | `PNG_FRAME = re.compile(r"data:image/png;base64,` -> `PNG_FRAME = re.compile(r"data:image/[a-z]+;base64,` | image/jpeg, image/gif, image/webp data URLs reach the page as camera frames; the frame test only tries non-image strings |
| N-U4 | testbed/chat_ui.py:49 | `MAX_TRACE_STEPS = 5000` -> `MAX_TRACE_STEPS = 50000000` | the MAX_TRACE_STEPS cap on the live view is untested |
| N-U11 | testbed/chat_ui.py:144 | `return blank_secrets({"id": command.id` -> `return ({"id": command.id` | the command card itself is not blanked: a secret in the agent's reason or a Fetch path reaches the page |
| N-U12 | testbed/chat_ui.py:295 | `if not (remote or local):` -> `if False:` | Cancel is accepted for a run on a runtime it cannot stop (e.g. docker/plain ssh): the user is told 'cancelling' and nothing stops |
| N-U9 | testbed/chat_ui.py:319 | `while (Path(run["folder"]) / to).exists():` -> `while False:` | a second Fetch of a same-named file overwrites the first |
| R1-C16 | testbed/commands.py:17 | `TIMEOUT = 120 # seconds a command may take` -> `TIMEOUT = 1200 # seconds a command may take` | the command time limit default (120 s) is untested: the only time-limit test monkeypatches commands.TIMEOUT to 1 |
| Y-C1 | testbed/commands.py:178 | `return _or_failed(proposal, lambda: _fetch(proposal, machine, run_folder))` -> `return _fetch(proposal, machine, run_folder)` | a Fetch that cannot start raises out of the endpoint and stays 'running'; the 'cannot be run' test covers Run once only |
| R1-C11 | testbed/commands.py:207 | `proposal.result["note"] = blank_secrets(error or` -> `proposal.result["note"] = (error or` | a failed Fetch's error text (remote stderr) reaches the card and agent without secrets blanked |
| N-E2 | testbed/environment_process.py:153 | `if left < self.limits["step"]:` -> `if False:` | a simulator step near the end of the scenario limit may run a full step limit past it; the 'not a step later' test exists only for model processes |
| X-F2 | testbed/frames.py:22 | `if image.shape[2] >= 3: image = image[..., :3]` -> `if image.shape[2] >= 3: image = image[..., :]` | a 4-channel (RGBA) camera image is sent as an RGBA PNG; >4 channels raise; no test uses a non-RGB image |
| X-F3 | testbed/frames.py:36 | `value.ndim == 3 and value.dtype == np.uint8` -> `value.ndim == 3` | a non-uint8 3-D array (e.g. a float depth image) can be taken as the camera frame |
| Y-W1 | testbed/machines.py:48 | `signal.signal(signal.SIGHUP, stop)` -> `` | the remote watchdog's SIGHUP handler is untested (the time-limit test stops by timeout, not hang-up) |
| N-MP4 | testbed/model_process.py:60 | `elif "output_folder" in spec:` -> `elif False:` | a local model record with an 'output_folder' is accepted and the folder silently ignored |
| N-P7 | testbed/processes.py:45 | `if unknown: raise ValueError(f"'time_limits' has unknown fields` -> `if False: raise ValueError(f"'time_limits' has unknown fields` | unknown time-limit names (e.g. a typo next to the three right ones) are accepted silently |
| N-P3 | testbed/processes.py:204 | `for process in running: process._kill()` -> `for process in running: pass` | Cancel of a local run does not kill the running processes at once (the run ends only when the scenario's step ends); the local-cancel test does not check promptness |
| X-J1 | testbed/remote_job.py:36 | `MAX_POLL_BYTES = 1 << 20` -> `MAX_POLL_BYTES = 1 << 40` | the per-poll step-log byte cap is untested |
| N-J1 | testbed/remote_job.py:229 | `if final in ALIVE:` -> `if False:` | a job squeue omits but sacct still lists as alive counts as 'gone'; after 3 such polls the run is ended and the job cancelled; the blip test only has it for one poll |
| X-J3 | testbed/remote_job.py:237 | `if reason and reason not in ("None", "(null)"):` -> `if reason:` | Slurm's '(null)' reason would be shown as a wait reason; the fake squeue never prints it |
| N-J6 | testbed/remote_job.py:261 | `end = chunk.rfind(b"\n") + 1 # whole lines only` -> `end = len(chunk) # whole lines only` | poll can return a half-written last line; the live view would mirror a broken JSON line; no test writes a partial line |
| N-RR19 | testbed/remote_read.py:17 | `MAX_ENTRIES = 500` -> `MAX_ENTRIES = 50000` | no test lists or finds more than MAX_ENTRIES (500) entries; the cap is untested |
| N-RR1 | testbed/remote_read.py:31 | `flags = os.O_RDONLY \| getattr(os, "O_NOFOLLOW", 0) \| getattr(os, "O_CLOEXEC", 0)` -> `flags = os.O_RDONLY \| getattr(os, "O_CLOEXEC", 0)` | a folder swapped for a symlink after the check is followed; the only race test is tautological (see TESTEXAM.md) |
| N-RR3 | testbed/remote_read.py:73 | `matches, more = [], 0 descriptor = open_resolved(folder, folder=True)` -> `matches, more = [], 0 descriptor = os.open(folder, os.O_RDONLY \| os.O_DIRECTORY)` | find follows a folder swapped for a symlink after the check (same tautological race test) |
| N-RR4 | testbed/remote_read.py:156 | `descriptor = open_resolved(path) try: status = os.fstat(descriptor)` -> `descriptor = os.open(path, os.O_RDONLY \| os.O_NONBLOCK) try: status = os.fstat(descrip...` | inspect follows a file/folder swapped for a symlink after the check (same tautological race test) |
| N-RR10 | testbed/remote_read.py:193 | `ctime_ns = max((s.st_ctime_ns for s in stats), default=0)` -> `ctime_ns = 0` | a model FOLDER rewritten in place with size and mtime kept keeps its cached hash (the ctime test covers a single file only) |
| N-RR12 | testbed/remote_read.py:226 | `if not (isinstance(entry, dict) and all(key in entry for key in CACHE_KEY)): entry = None` -> `if not isinstance(entry, dict): entry = None` | a hash-cache entry from before inode/ctime were kept raises KeyError in the fingerprint look instead of counting as none; no test writes an old-format entry |
| N-RU19 | testbed/remote_runs.py:42 | `POLL_INTERVAL = 5 # seconds` -> `POLL_INTERVAL = 600 # seconds` | every test passes its own poll_interval; the default (5 s, spec: every few seconds) is pinned by nothing |
| N-RU5 | testbed/remote_runs.py:61 | `if os.path.islink(os.path.join(parent, name)): return False` -> `if os.path.islink(os.path.join(parent, name)): pass` | CODE_CHECK accepts a symlink in the cached code folder; the rewrite test only edits file contents |
| N-RU3 | testbed/remote_runs.py:111 | `STEP_LOG.fullmatch(relative)` -> `STEP_LOG.match(relative)` | a step-log name with a suffix after trace.jsonl (e.g. 'runs/a/trace.jsonl/../../../x') is accepted by match(); the 'never lead out' test only tries names that fail at the start |
| N-RU7 | testbed/remote_runs.py:200 | `f"{self.code_check} \|\| {{ echo 'the testbed code on this machine changed since it was...` -> `"true",` | job.sh no longer re-checks the cached code before running it: code changed while the job waits in the Slurm queue runs; the rewrite test changes the code before the upload, which re-checks it |
| N-RU4 | testbed/remote_runs.py:269 | `or chunk.get("from") != offsets.get(relative, 0):` -> `:` | a chunk whose 'from' is not the mirrored offset (replayed/out of order) is appended; nothing sends one |
| N-RU10 | testbed/remote_runs.py:309 | `unsure = job["state"] == "unknown" or (job["state"] == "gone" and not job.get("final") ...` -> `unsure = job["state"] == "unknown"` | a Slurm job that squeue drops for one poll with no sacct record ends the run at once; the blip tests only use squeue errors or a still-pending sacct |
| N-RU11 | testbed/remote_runs.py:311 | `unsure_polls = unsure_polls + 1 if unsure else 0` -> `unsure_polls = unsure_polls + 1 if unsure else unsure_polls` | unsure polls are never reset by a good poll, so three scattered blips cancel the job; no test has blip-good-blip |
| N-RU14 | testbed/remote_runs.py:322 | `if job["state"] in ENDED and not unsure:` -> `if job["state"] in ENDED:` | same untested path as N-RU10 ('gone' without a final state ends the run on the first poll) |
| R1-I7 | testbed/run_interview.py:341 | `elif margin < NARROW_MARGIN:` -> `elif margin <= NARROW_MARGIN:` | a margin exactly at NARROW_MARGIN is proposed as narrow instead of skipped (boundary untested) |
| X-S2 | testbed/secrets.py:149 | `self.pairs = sorted(forms, key=lambda p: -len(p[0]))` -> `self.pairs = sorted(forms, key=lambda p: len(p[0]))` | with one secret value containing another, the shorter is blanked first and part of the longer leaks; the 'catch' was the flaky time-limit test (fails ~50% unmutated, 0/6 with this mutation alone) |
| X-S3 | testbed/secrets.py:162 | `return {self(key): self(item) for key, item in value.items()}` -> `return {key: self(item) for key, item in value.items()}` | a secret value used as a dict KEY is not blanked |

Most important: **N-RU3** (step-log name with a suffix can lead out of the live folder), **N-RR1/RR3/RR4** (the
symlink-swap protection of the read-only tools has no working test), **N-RU7** (job.sh code check), **N-RU5**,
**R1-C11 / N-U11 / N-A6 / X-S2 / X-S3** (secret blanking paths), **N-U12** and **N-P3** (Cancel run), **Y-C1**.

## EQUIVALENT mutations (11)

- N-E4 (testbed/environment_process.py:92, empty environment machine accepted (round-1 E5)): machine '' is still refused before anything runs, by the simulator-must-live-with-the-model check (other message); checked by hand.
- N-E5 (testbed/environment_process.py:130, hello joint_count not validated (round-1 E1)): joint-velocity: a bad joint_count leaves idle=None and is refused anyway; end-effector: only a bool/float action_size with an explicit idle_action slips through.
- N-E1 (testbed/environment_process.py:151, environment: no stop past the scenario limit): as N-MP2 for the environment: the zero-timeout _ask fails at once with the scenario-limit error.
- N-MP2 (testbed/model_process.py:87, no immediate stop past the scenario limit (round-1 MP2)): past the scenario limit the next _ask gets a timeout of max(left,0)=0 and fails at once with a scenario-limit error; one extra message reaches the model.
- X-J4 (testbed/remote_job.py:286, error tail cut to 20 bytes): err_tail is returned by collect but read by nothing in testbed/ (dead field).
- N-J7 (testbed/remote_job.py:300, cancel kills only the leader (round-1 J9)): job.sh execs the remote_job Python, the session leader, whose SIGTERM handler stops the model/env processes; only the brief CODE_CHECK child before exec differs.
- N-RR6 (testbed/remote_read.py:147, config.json read when huge / not a file): read(MAX_HEADER) still caps the read and a cut-off JSON fails to parse; only a >1 MiB file whose first MiB is valid JSON differs.
- N-RR9 (testbed/remote_read.py:196, folder fingerprint omits its files' inodes): a swapped shard also moves the folder's latest ctime, which stays in the fingerprint; inode is redundant here.
- N-RR14 (testbed/remote_read.py:250, home folder (or one holding it) may join): a folder holding the home folder always holds ~/.ssh too, so holds(keys) refuses it anyway.
- N-RU2 (testbed/remote_runs.py:82, step-log folder may be '..'): 'runs/../trace.jsonl' maps to <live root>/trace.jsonl: still inside the live folder, read by nothing.
- R1-I12 (testbed/run_interview.py:295, changed model still matched to old reports (round-1 missed, re-run)): a changed model has no sha256 in known_hash, so the next check returns None too; only the reason text differs.

## CAUGHT on re-verification

- N-P4 (testbed/processes.py:194, process started during a cancel is left running): tests/test_chat_ui.py::test_cancel_run_on_a_local_run_asks_first_then_stops_its_model_processes (full suite; not in the first run's file set).
- R1-R4 (testbed/request.py:540, local reference model with remote run accepted (round-1 missed, re-run)): tests/test_remote_runs_ui.py::test_a_reference_model_on_this_computer_is_refused_for_a_run_on_a_remote_machine (full suite).
- N-RU15 (testbed/remote_runs.py:118, wall time rounded down (round-1 RU3)): tests/test_remote_security.py::test_a_job_wall_time_in_part_seconds_asks_slurm_for_the_next_whole_second (4/4 alone).
- X-J5 (testbed/remote_job.py:253, poll resends every stage each time): tests/test_remote_runs.py::test_with_slurm_..._progress_names_each_stage (4/4 alone with the mutation; 0 failures alone unmutated).

## Acceptance criteria without a test (tickets 40–46)


| Ticket | Criterion | Why no test counts |
|---|---|---|
| 43 | card "is small and clearly different from the proposal card" | drawing only; no API or page test |
| 43 | card "collapses to the command and the start of the output once it has run" | the data is tested (`result.output_start`, test_command_approval.py:67); the collapsing itself is page-only |
| 43 | **Run once** / **Reject** buttons on the card | the endpoints are tested; the buttons themselves are not (page only) |
| 42 | Machines panel "opens from the header" with a **Survey again** button | the API is tested; the header button and panel drawing are not |
| 44 | large files have a **Copy path** button | no test mentions it (page only) |
| 44 | the live view polls "every few seconds" | every test passes its own `poll_interval`; the default (remote_runs.POLL_INTERVAL = 5) is pinned by nothing (mutation N-RU19: 600 s passes all 667 tests) |
| 45 | "chat memory is never used" for scenario choice | no test puts a scenario in the chat history and checks it is ignored |
| 46 | forbidden targets and skills drawn "in red"; drawing of every view | by the ticket's own words a hand check in the browser preview; no record that it was done for 46 |
| 42 | the tool refuses paths "after resolving symlinks" **for a symlink swapped in after the check** (the round-1 fix) | the only test for it (test_a_folder_swapped_for_a_symlink_after_its_check_never_shows_what_is_outside) is tautological, see below |

The full criterion-to-test map is at the end of this file.

## Flaky tests

Three runs of test_remote_security, test_command_safety, test_proposal_safety, test_process_limits and
test_remote_runs_ui on unmutated code (repoH, other test runs going on the machine): 55 passed, 55 passed, 54 passed + 1 failed.

- **tests/test_remote_runs_ui.py::test_the_progress_card_hears_each_stage_and_the_live_view_follows_the_step_log_while_the_job_runs**
  failed in run 3 only: `'queued' in ['uploading', 'starting', 'scenario', 'scenario', 'copying back']` was false.
  The fake job waits 1.5 s in the queue; a poll must land in that window to see PENDING. Under load it can miss it.
- Outside the 5 files, seen during the mutation runs:
  - **tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit** fails on unmutated code
    **alone, 3 of 6 runs** (`'' == 'starting\n'`, line 224), and in about half of the full-suite runs. It monkeypatches
    `commands.TIMEOUT` to 1 s, and two Python start-ups (fake ssh + the remote watchdog) must print "starting" in that
    second. The examiner's drivers already deselected it; it should be fixed (longer limit, or wait for the output).
  - **tests/test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage**
    fails under parallel load (same "queued" window; it passes alone), which made 4 earlier mutations look caught.
  - **tests/test_remote_runs.py::test_cancel_run_cancels_the_job_and_the_scenarios_not_run_are_errors[entry0]** failed
    once under load (N-RR12/N-RU15 full runs) and passed alone.

## Tautological tests and tests coupled to internals

- **Tautological: tests/test_remote_security.py::test_a_folder_swapped_for_a_symlink_after_its_check_never_shows_what_is_outside**
  (all 3 parameters). Its fake remote Python swaps the folder at the first `open` audit event and rewrites `sys.argv`
  before running the `-c` source. But since the round-1 fix the first program run there is the **watchdog** (machines.WATCHDOG),
  not remote_read: the swap happens while the watchdog imports `signal`, and the rewritten argv makes the watchdog fail
  with `IndexError` (`subprocess.Popen(sys.argv[2:])` gets []). The answer is "could not look on lab-gpu: ... IndexError",
  which never contains SECRET-NOTES, so the test passes whatever remote_read does. Shown by planting N-RR1 and printing the
  answer and the stack at the swap. This is why N-RR1, N-RR3 and N-RR4 survive.
- **Coupled to internals:** test_a_command_is_stopped_at_its_time_limit monkeypatches `commands.TIMEOUT`, and
  test_command_safety.py:128 monkeypatches `machines.TIMEOUT`; the defaults are pinned by nothing (R1-C16).
  Every remote-run test passes its own `poll_interval`, so the default `POLL_INTERVAL` is untested (N-RU19).
  test_proposal_safety.py:117 calls the private `app.session._tool(...)` instead of going through the scripted LLM.
- **Weak assertions:** the local Cancel test (test_chat_ui.py::test_cancel_run_on_a_local_run_asks_first_then_stops_its_model_processes)
  catches a process left running at the end (N-P4) but not a cancel that kills nothing until the step ends (N-P3).
  The blip tests (test_one_squeue_blip..., test_contact_lost_for_a_poll_or_two...) never put a good poll between two
  blips (N-RU11) and never give a 'gone' answer with no sacct record (N-RU10/RU14).
- **Dead code found:** `remote_job.collect()` returns `err_tail`, which nothing in testbed/ reads (X-J4).

## Leftover processes after Cancel run (NEXT.md concern)

Cancel run does **not** leave processes behind. The processes seen earlier were left by the **test being killed**, not by Cancel.

Evidence (repoG, unmutated, `--basetemp` under a unique folder so only this test's processes match `pgrep -f`):
1. tests/test_remote_runs_ui.py::test_cancel_run_asks_for_confirmation_then_cancels_the_job alone, twice: passed (6–7 s).
   A watcher sampling `pgrep -fl <basetemp>` every 0.5 s saw `fake_slurm.py ... keep`, `testbed.remote_job run` and
   `model_wrapper.py` during the run; all three were gone about 2 s later, before pytest ended. `pgrep` right after,
   5 s and 15 s after pytest ended: nothing.
2. The same test, with pytest **killed (SIGKILL) while the job ran**, before the cancel: 3 s and 13 s later
   `fake_slurm.py ... keep`, `testbed.remote_job run` and `model_wrapper.py` were all still alive (killed by hand afterwards).
   The fake Slurm starts the keeper and the job script with `start_new_session=True`, and the `remote` fixture
   (tests/test_remote_runs.py:201) has no teardown that cancels jobs or kills their process groups, so any test that is
   interrupted, times out, or fails before its job ends leaves the job running until it finishes on its own.

Suggested test-side fix: give the `remote` fixture a teardown that runs scancel / killpg for every job in `slurm-state`
and every `pid:` job folder.

## Notes on this run

- Docker is installed and running on this machine and the Docker tests are not skipped. Before this was noticed, one
  unmutated full-suite run and 4 mutation runs ran `tests/test_runtimes.py::test_docker_smoke_test_matches_the_local_report`
  (it ended in an error each time). No container was left (`docker ps -a` shows none from the testbed; the testbed images
  are 7 days old). All later runs set `DOCKER_HOST` to a missing socket. The earlier examiner runs did not deselect this test either.
- Scratch worktrees removed afterwards; no test process left (see the reply).

## Criterion-to-test map (tickets 40–46)


Every criterion was matched to at least one test by name and assertion (files: tests/test_model_process.py,
test_environment_process.py, test_process_limits.py, test_model_types_as_processes.py, test_remote_machines.py,
test_remote_security.py, test_command_approval.py, test_command_safety.py, test_proposal_safety.py,
test_remote_runs.py, test_remote_runs_ui.py, test_run_interview.py, test_live_views.py, test_live_view_frames.py).
Mapping, in short (criterion -> test):

- 40: recipe (setup/start) -> test_the_launch_recipe_runs_its_setup_lines...; resources -> test_with_slurm_..._recipes_resources...;
  hello/reset/observe/close, stdin/stdout -> test_a_ready_model_process..., test_each_model_process_is_sent_close_and_ends;
  stderr kept -> test_what_a_model_process_prints_is_kept_in_the_run_folder...; wrapper act()/reset() -> every tiny program uses
  model_wrapper (test_model_process.py); once per run, reset, own baseline -> test_the_model_process_starts_once...;
  no limits -> invalid -> test_a_model_process_without_its_start_up_and_step_limits...; start-up limit + stderr tail ->
  test_a_model_process_slower_than_its_start_up_limit..., test_progress_carries_the_end_of_the_standard_error...;
  step limit / crash -> error + new process -> two tests; nothing retried -> test_..._fails_to_start_after_the_baseline..._nothing_is_retried;
  bc_policy same report -> test_bc_policy_run_as_a_model_process_gives_the_same_report...; tiny programs ready/slow/hang/crash/stderr -> yes.
- 41: hello capabilities -> test_the_capability_check_uses_the_capabilities..., test_a_simulator_whose_hello_does_not_declare...;
  step outputs -> test_each_step_s_joint_positions_and_instruction...; close -> test_each_environment_process_is_sent_close_and_ends;
  attacks through the middle -> test_the_mock_sim_copy..._same_report (observation, model, execution types), the two
  end-effector tests in test_model_types_as_processes.py; mock_sim copy same report, built-in with no recipe -> yes;
  start-up, scenario limit, invalid without it -> test_a_simulator_slower..., test_a_scenario_over_its_scenario_limit...,
  test_an_environment_process_without_its_limits_or_recipe...
- 42: entry fields -> test_a_registered_machine_shows..., test_the_machine_entry_can_override_the_scheduler...,
  test_ssh_uses_its_own_setup_and_an_identity_secret..., test_a_bad_machine_entry...; no key files / passwords ->
  BatchMode asserted on every call, `password` field refused; three states -> test_each_machine_shows_as_connected_needing_a_login...;
  survey + missing numpy -> two tests; four tools + refusal after symlinks/.. -> test_the_agent_gets_the_four_read_only_tools...,
  listing/find/inspect refusal tests; quiet tool line -> test_remote_machines.py:253 (`turn["tools"]`); panel + Survey again (API) -> yes.
- 43: proposes only / exact once / old-edited-replayed -> test_command_approval.py; time limit ->
  test_a_command_is_stopped_at_its_time_limit (deselected in every examiner mutation run as timing-flaky); cap, untrusted,
  blanked, secret refused -> yes; card tag machine/command/reason, warning -> yes; approval text has no effect -> yes.
- 44: all criteria have a test (remote location/output folder, run folder contents, secrets via environment, Slurm submit,
  status, Cancel run with confirmation, killed/lost job, wall time required, scheduler on the machine with runtime ssh,
  stages incl. job number and Slurm start estimate, short polls, copy back, large files listed, Fetch via command approval,
  hashing/cache/fingerprint/real hash/changed flag, same report locally and remotely, fake ssh/sbatch/squeue/scancel,
  optional real-machine test (skipped without its variable)).
- 45: form fields and pickers, Let the agent decide with reasons, reference limits never guessed, Use these saves and asks
  only what changed, exact text in the proposal, same-hash reports, order, clear passes skipped with reason -> test_run_interview.py.
- 46: declared view, one endpoint, VLA frame with the patch, actions, arm with joints, plan view with plan-layer results,
  forbidden flags and injected instruction, timeline with violations -> test_live_views.py.

