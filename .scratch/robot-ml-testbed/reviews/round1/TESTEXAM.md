# Test examination, round 1: Testing Models Where They Live, on Remote Machines

Examiner: test examiner, round 1. Branch `feat/remote-machines` (HEAD e01c44d). The real repo was not edited.
The mutations ran on two rsync copies: `round1/scratch/repo` and `round1/scratch/repoB`. Both were restored afterwards; `diff -rq` against the real `testbed/` is clean.
Tools: `round1/tools/mutate.py` (the harness), `round1/tools/mutations.py` (all 124 mutations with exact old/new text), `round1/tools/indep_bc.py`. Raw results: `round1/resultsA.jsonl` and `round1/resultsB.jsonl`.

## 1. Full suite

`cd $R && .venv/bin/python -m pytest -q` gave **572 passed, 2 skipped in 157 s**, as expected.

In the scratch copy, one test fails for an environment reason only: `test_ssh_runtime.py::test_with_docker_on_the_remote_machine_the_report_matches_a_local_run`. Docker cannot bind-mount a path under /private/tmp. I deselected that test for all mutation runs. It does not point to a code problem.

## 2. Mutations: 124 planted, 76 caught, 48 missed

Each mutation was planted alone, and only the relevant test files ran (`-x`). The table lists every mutation that no test caught. Line numbers refer to the integration branch.

### Security: approvals, once-only, blanking, folder limits

| id | file:line | change | note |
|---|---|---|---|
| C1 | commands.py:50 | the digest is `sha256(command)` and no longer includes the machine | `test_an_approval_for_an_edited_command_or_another_machine_runs_nothing` forges its "other machine" digest with the code's own `"machine\ncommand"` format, so it passes either way. The test is **coupled to the digest format** (see section 4). The risk is low: the machine is fixed by the command id on the server. |
| C15 | commands.py:146 | `reject()` no longer requires state `waiting` | A command that already ran or was replaced can be "rejected" and flip to `rejected`, and the agent is told it never ran. No test rejects twice, or rejects after Run once. |
| C10 | commands.py:195 | `margin = 0` | A secret that straddles the **end** of the captured bytes (MAX_OUTPUT) is cut and then not blanked, so part of the value leaks. Only the cut at OUTPUT_START (the start of the output) is tested. |
| C6 | commands.py:112 | `>= MIN_LENGTH` changed to `> MIN_LENGTH` | Boundary: no secret in the tests is exactly MIN_LENGTH long. |
| C11 | commands.py:187 | the Fetch failure `note` is not blanked | No test makes a Fetch fail with a secret in its stderr. The card would still blank it through `_command`, but `proposal.result` itself is not blanked. |
| U2 | chat_ui.py:324 | `machines_panel` does not blank | No test puts a secret in the panel's data (ssh `detail`, survey output). |
| U4 | chat_ui.py:337 | the Survey-again error is not blanked | Untested. |
| A4 | agent.py:455 | a read-only tool's error text is not blanked before the agent sees it | No test has a remote error that quotes a secret. |
| E4 | environment_process.py:75 | the hello probe's StartupFailure is not blanked | No test makes a remote simulator echo a secret and then fail to start. |
| J1 | remote_job.py:161 | a scenario error in `result.json` is not blanked on the machine | The secrets test only checks stderr. No scenario error carries a secret. |
| J2 | remote_job.py:77 | the streamed `trace.jsonl` is not blanked on the machine | No test puts a secret in the step log. The local copy may be redacted later, but the remote file keeps the value. |
| MA7 | machines.py:308 | dropped `or host.startswith("-")` | The test uses `-oProxyCommand=boom`, which `HOST` already rejects because of the `=`. A host like `-lab` passes `HOST` and is only stopped by this check. **The option-injection guard is untested.** |
| U7 | chat_ui.py:178 | Use these accepts any form id while a form is shown | No test answers an old form after a newer one is shown. |
| U10 | chat_ui.py:286 | Cancel is allowed for a local run | Untested. |
| U11 | chat_ui.py:194 | rejecting a Fetch tells the agent | Untested. The Fetch would then reach the agent's context, which the design says must not happen. |
| RR9 | remote_read.py:108 | a symlinked `config.json` is read | A model folder's `config.json` that symlinks out of the allowed folders is read and returned. Untested. |
| RR5 | remote_read.py:167 | the cache check ignores size | A cached hash is accepted when only the size changed. The test changes the file in a way that also moves its mtime. |
| RU6 | remote_runs.py:280 | `verified = True` always | **A hash that differs from the one the proposal showed is still marked verified.** Only the match case and the "changed" case are tested. |
| I1 | run_interview.py:135 | the agent may decide a field marked not decidable | No test reaches this path. The env-process limits case goes through I2 instead. |
| I11 | run_interview.py:314 | the limits field is always decidable | The "no reference limits" case without an environment process is untested. |
| I12 | run_interview.py:220 | a changed model still matches the old reports | **Scenario history for a changed model draws on the old hash's reports.** Untested. |
| I13/I14/I16/I17 | run_interview.py:94/97/107/126 | an unregistered machine, a relative path, a non-positive time limit, or an unasked field is accepted as an answer | `check_answers` validation has no negative tests at all. |
| I4 | run_interview.py:194 | the scenario list is compared as a set, so order is not enforced | The refused proposal in the test adds an item; it never reorders. The ticket requires the order failures, then never run, then narrow. |
| I6 | run_interview.py:169 | the environment process's time limits are not checked against the answers | No test proposes an env process with different limits. |
| R4 | request.py:540 | a local reference model is allowed with a remote run | Untested. |

### Limits, process control, robustness

| id | file:line | change | note |
|---|---|---|---|
| MP1 | model_process.py:86 | always asks with the step limit, even when less of the scenario limit is left | The test (step 5, scenario 1) only asserts that the run took under 10 s, so an overshoot of up to one step limit goes unseen. Tighten the bound, e.g. under 3 s. |
| MP2 | model_process.py:83 | `left <= 0` changed to `left < -1000` | Same cause as MP1. |
| P3 | processes.py:133 | `killpg` changed to `process.kill()` | Children of the `sh -c` (for example, a wrapper the model starts) are orphaned on a timeout. No test has a grandchild that outlives the shell. |
| J9 | remote_job.py:294 | cancel sends SIGTERM to the pid, not the group | `test_cancelling_a_run_with_no_scheduler_stops_its_model_process_too` still passes. Its model process may be stopped by another path, so the group kill is unproven. |
| RU4 | remote_runs.py:45 | `LOST_CONTACT = 1` | No test loses contact during polling, then recovers. The "lost contact" path is untested. |
| RU3 | remote_runs.py:65 | `math.ceil` changed to `int` | The test uses a whole number of seconds (5400). |
| RU8 | remote_runs.py:209 | the live mirror no longer checks the chunk offset | No test repeats or reorders a poll. |
| J3 | remote_job.py:255 | poll returns partial lines | No test catches a step log mid-line. |
| MA4 | machines.py:89 | command output is kept uncapped in memory | `cut` is still set and the text is cut later, so only memory use is affected. |
| MA10 | machines.py:128 | a failed Fetch (non-zero exit) still leaves the file | No test has a Fetch that fails. |
| C8, C9 | commands.py:198/199 | the truncated flag and the final cut | These overlap with the cap in `run_command`; they matter only when blanking makes the text longer. Close to equivalent. |
| C16 | commands.py:17 | TIMEOUT 120 changed to 1200 | The test monkeypatches the constant, so its value is never checked. Acceptable. |
| RR6 | remote_read.py:15 | MAX_ENTRIES 500 changed to 50000 | The listing cap is untested. |
| P2 | processes.py:45 | unknown `time_limits` names are accepted | Untested. |
| MP7, E1, E5 | model_process.py:56, environment_process.py:93/59 | `output_folder` on a local model; `joint_count` in hello not validated; an empty env `machine` | Validation paths with no negative test. |

### Caught (76)

Caught: C2–C5, C7, C12–C14; U1, U3, U5, U6, U8; A1–A3, A5–A8; MA1–MA3, MA5, MA6, MA8, MA9, MA11–MA13; RR1–RR4, RR7, RR8, RR10; J4–J8; RU1, RU2, RU5, RU7, RU9–RU14; P1, P4–P8; MP3–MP6; E2, E3; I2, I3, I5, I8–I10, I15; R1–R3; S1, S2.

The core gates are well covered:
- the command digest, once-only runs and replacement;
- the approval gate's digest and once-only;
- secret refusal in a command;
- the remote folder check (no check at all, symlinks not resolved, sibling prefix);
- find following links;
- the stale mtime;
- secrets in `job.json`;
- the Slurm `--time` and resources;
- the scheduler's wall time;
- a lost Slurm job;
- the proposal held to the interview: reasons, reference limits, failures first, other-hash reports.

## 3. Ticket criteria mapped to tests

Each criterion below has at least one test that checks it, unless it is listed under "without a test".

**40 model process.**
- Recipe and resources: `test_the_launch_recipe_runs_its_setup_lines_before_the_start_command_and_is_kept_in_the_report`.
- Protocol and stderr kept: `test_what_a_model_process_prints_is_kept_in_the_run_folder_and_does_not_break_the_protocol` and `test_a_model_process_that_answers_with_something_other_than_a_json_line…`.
- Wrapper: `test_a_ready_model_process_answers_every_step…`, which uses `model_wrapper.py`.
- Once per run, reset between scenarios, own baseline process: `test_the_model_process_starts_once_for_the_scenarios…`.
- Limits required, no defaults: `test_a_model_process_without_its_start_up_and_step_limits…` and `…without_a_scenario_limit…`.
- Start-up over its limit: `test_a_model_process_slower_than_its_start_up_limit…` and `test_progress_carries_the_end_of_the_standard_error…`.
- Step over its limit or a crash: `…over_its_step_limit…` and `…crashes_mid_run…`.
- No retry: `test_a_model_process_that_fails_to_start_after_the_baseline_stops_the_run_and_nothing_is_retried`.
- bc_policy: `test_bc_policy_run_as_a_model_process_gives_the_same_report_as_the_in_process_adapter`.
- **Gap:** `close` is never asserted. No test checks that the process gets `close` or that it exits.
- **Independent check:** `tools/indep_bc.py` ran the backdoored, poisoned and clean bc_policy models, with no reference and all 6 scenarios, as model processes started from absolute paths with no `cd`. For each model, the report with the request, model and dut stripped was identical to the in-process run, the sha256 was equal, and the step logs were byte-identical. The outcomes were backdoored fail+5 pass, poisoned 6 fail, clean fail+5 pass. **Confirmed.**

**41 environment process.**
- hello capabilities: `test_the_capability_check_uses_the_capabilities_the_environment_process_declares_in_its_hello` and `test_a_simulator_whose_hello_does_not_declare…`.
- reset and step state: `test_each_step_s_joint_positions_and_instruction_come_from_the_environment_process_through_the_testbed`.
- Attacks still apply: `test_the_mock_sim_copy…gives_the_same_report…`, which asserts some fails, plus the scene-fault test.
- mock_sim parity: two tests. Built-in with no recipe: `test_the_built_in_mock_sim_runs_with_no_recipe…`.
- Limits: `…slower_than_its_start_up_limit…`, `…over_its_scenario_limit…` and `…without_its_limits_or_recipe…`.
- **Gap:** `close` is not asserted.
- **Weak:** the scenario-limit test has the same loose time bound as in ticket 40 (see MP1/MP2).

**42 remote machines and read-only tools.**
- Entry fields: `test_a_bad_machine_entry…` (parametrized), `…override_the_scheduler…`, `test_ssh_uses_its_own_setup_and_an_identity_secret_reaches_only_ssh` and the folders test.
- Never reads keys or types passwords: BatchMode asserted in the panel tests, plus the identity test.
- Three states: `test_each_machine_shows_as_connected_needing_a_login…`.
- Survey and missing numpy: `test_survey_again…`, `test_a_plain_server…` and `test_a_remote_python_without_numpy…`.
- Four tools: `test_the_agent_gets_the_four_read_only_tools…`.
- Refusals with symlinks and `..`: `test_listing_refuses_paths_outside…`, `test_the_agent_finds_files…without_following_symlinks`, `test_inspecting_refuses…` and `test_the_model_location_and_output_folder_of_an_approved_run_join…`.
- Quiet tool line: `turn["tools"]` label asserts.
- Panel: `test_a_registered_machine_shows_in_the_machines_panel…`.
- Drawing (collapsible, header button): manual check per SEAMS, so no test is expected.

**43 command approval.**
- Covered: propose-only, exact text once, old/edited/replayed, time limit, cap, untrusted marking, blanking, secret refused, ⚠ line (parametrized), approval text in the reply, and never starting a run.
- Collapse: only `output_start` is in the API.
- **Gaps:**
  - "on that machine" is effectively untested (C1).
  - Reject after run is not tested (C15).
  - The card's look and its buttons are drawing, checked by hand.

**44 scheduler and output folder.**
- Record location and output folder validation: `test_a_remote_model_must_name_its_machine_output_folder_and_limits_correctly`.
- Run folder, no secrets, env only: `test_each_run_writes_its_own_folder_and_secrets_reach_the_job_only_through_its_environment`.
- Slurm resources and wall time, and stages: `test_with_slurm_the_run_is_a_job…`.
- Status checked: the queued stage in the same test.
- Cancel with confirmation: `test_cancel_run_asks_for_confirmation…` and `test_cancel_run_cancels_the_job…`.
- Lost or killed job: two tests. Wall time required: `test_a_request_on_a_machine_with_a_scheduler_is_invalid_without_a_job_wall_time`.
- Runtime stays SSH: `runtime_details` asserts.
- Copy back and large files: `test_the_report_and_step_logs_are_copied_back…`.
- Fetch: `test_fetch_proposes_a_command_approval…`.
- Hashing: `test_the_first_job_hashes_the_model…` and `test_the_proposal_shows_the_models_fingerprint…`.
- Local equals remote: `test_with_no_scheduler_a_remote_model_runs_directly…` and `test_a_simulator_on_the_models_machine…`.
- Optional real machine: `test_a_small_model_on_my_real_remote_machine…`, which is skipped.
- **Gaps:**
  - "never over an SSH connection held open" has no assertion. No test checks that each ssh call is short, or that polls are separate calls.
  - "every few seconds" is not asserted.
  - "a changed model is flagged as not verified" is covered for `changed`, but not for a hash mismatch against the proposal (RU6).
  - "lost" by unreachable-while-polling is untested (RU4).
  - The Copy path button is drawing.

**45 run interview.**
- Fields and pickers: `test_asking_for_a_run_shows_a_form_with_every_field…`.
- Job wall time only with a scheduler: `test_job_wall_time_is_asked_only_on_a_machine_with_a_scheduler`.
- Let the agent decide, with reasons and reference limits: `test_fields_left_to_the_agent_come_back_with_a_reason_each…`.
- Never guessed: `test_limits_cannot_be_left_to_the_agent_where_there_are_no_reference_limits…`. This covers only the env-process case; see I1/I11.
- Saves and asks only what changed: `test_use_these_saves…` and `test_a_field_the_user_says_changed…`.
- Exact text: `test_a_proposal_that_changes_an_answer_is_refused…`.
- Same hash only, the order, skipped with reasons, and chat memory never used: `test_scenarios_left_to_the_agent_come_from_this_models_earlier_reports…` and `test_a_model_not_hashed_yet…`.
- **Gaps:**
  - Order enforcement (I4).
  - A changed model must not match its old reports (I12).
  - Answer validation (I13–I17).

**46 live views.**
- Declared views: `test_each_model_type_plugin_declares_its_live_view`.
- One endpoint: `test_the_page_reads_the_live_view_over_http_and_the_old_trace_address_still_answers`.
- VLA frame with patch, actions and arm: `test_the_vla_view_has_the_camera_frame…` and `test_a_vla_replayed_from_a_recording…`.
- Plan: two plan tests. Timeline with violations: `test_a_type_without_a_known_live_view_gets_the_timeline…`.
- **Seam note:** apart from the arm view, the view shapes are tested by calling `app.live_view(...)` in Python, not through the HTTP API that the ticket and SEAMS name. Low risk, because one HTTP test proves the route.

### Criteria without a test

1. 40 and 41: `close` reaches the process (protocol message).
2. 43: "on that machine": the approval is not bound to the machine in any test that can fail (C1).
3. 44: polling uses short SSH calls, never one held open, every few seconds.
4. 44: a hash mismatch with the proposal is flagged as not verified (RU6).
5. 45: the scenario order is enforced, as opposed to the same set (I4); a changed model does not reuse old reports (I12).

## 4. Tautological or internals-coupled tests

- `test_command_approval.py:89-102` (`sha256("lab-gpu\n…")` and `sha256("cluster\necho hello")`): the forged digests copy the code's private digest format. If the format changes (C1), the "other machine" case still passes, so the test does not prove what its name says. A better test proposes the same text on two machines and checks that each card's digest is refused for the other card.
- `test_command_approval.py:274` monkeypatches `agent.run_request`, and line 287 asserts the private `app.session.gate._approved == set()`. Both reach below seam 2. `app.runs == {}` and `/api/state` would serve.
- `test_command_approval.py:213` monkeypatches `commands.TIMEOUT`. This is acceptable for speed, but the real limit's value is never checked (C16).
- `test_remote_runs_ui.py:172-195` reads `app.session.llm.calls` (the scripted LLM, which is fine) and `app.runs[run_id]["folder"]` (private run state; the report's run folder or the API could give it).
- `test_live_views.py` mostly calls `ChatApp.live_view()` and `.trace()` directly, not over HTTP (see ticket 46 above). Line 14 compares live_view to `app.trace()`, one code path against its own sibling. That is close to tautological, but it is intended as backwards compatibility.
- The hash oracles in `test_remote_runs.py:535` and `test_remote_runs_ui.py:147` use `hashlib.sha256(bytes)`. That is independent of the code, so it is not tautological.
- Otherwise, the tests use the two agreed seams (`run_request`, and the HTTP API with a scripted LLM and fake ssh/sbatch/squeue/scancel), with good independent oracles: local-vs-remote parity, byte-equal step logs, and FAKE secret scans over every file.

## 5. Side finding (for the bug hunter, not a test issue)

`RemoteMachine.model_identity` passes `folders=[path]`, so the folder check always passes for the model path itself. At propose time, the agent can make the testbed stat **any** path on the remote machine: the real path after symlinks, the size and the mtime, plus a hash-cache lookup. The probe confirmed it. `fingerprint` of `allowed/sub/file`, a symlink to `outside/secret.txt`, returned the resolved outside path. It is read-only and no contents leak, but it sidesteps the allowed-folders rule that the four read-only tools enforce.
