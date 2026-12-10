# Round 1 triage (lead)

Sources: STANDARDS.md, SPEC.md, BUGHUNT.md (repros in round1/scratch/), TESTEXAM.md (mutation ids). Integration tip e01c44d.

## Must-fix — FIXER A (security and robustness)
Areas: commands.py, machines.py, remote_read.py, remote_runs.py, remote_job.py, processes.py, model_process.py, environment_process.py, live view frames.
- B06 (high): remote side can write any local file via _mirror keys; cached remote code reused unchecked. Contain mirror writes to the run's live folder (refuse absolute/.. keys); verify the cached code by hash before use (or re-upload when it differs).
- B01 (high): command output cut by bytes before blanking → partial secret. Blank on the full captured text, never across a cut; cover the END cut too (TESTEXAM C10).
- B02: model-process non-JSON error quotes line[:200] → partial secret. Blank before cutting.
- B14: secret value in a launch recipe (propose_request or run interview) not refused/blanked. Refuse like commands do.
- B03 (+ STANDARDS worst, TESTEXAM side finding): model_identity uses folders=[path] → stats anywhere. Only allow paths inside allowed folders; else show "not checked: outside your folders" on the proposal, never stat it.
- B10: approving a run silently widens the agent's read folders (home → ~/.ssh). The proposal must list folders that will join the agent's read scope; refuse a model location / output folder that is the remote home itself or "/" or contains ~/.ssh.
- B17: TOCTOU in remote_read between folder check and read. Open with O_NOFOLLOW / check the realpath of the opened fd (os.open dir fd + fstat) so a swapped symlink can't escape.
- B08: one failed squeue → job declared lost. Treat a failed/empty squeue as unknown, then ask sacct; only declare lost after repeated confirmed absence.
- B15: VLA frame any string → <img src> fetches any URL. Accept only data:image/png;base64 frames server-side and in the page.
- B16: an approved command that raises stays "running" forever. Mark it failed, tell the agent, allow nothing else.
- Story 21 / B04: command time limit leaves the command running remotely. Wrap remote commands in a remote time limit (e.g. `timeout`), and do the same for read-only calls.
- Missed security mutations (add the killing test for each): C1 (digest must bind the machine; test must not forge digests with the private format), C6, C10, C11, C15, U2, U4, A4, E4, J1, J2, MA7, RU6, RR5, RR9.
- Missed limit/robustness mutations: MP1/MP2 (assert scenario limit within a tolerance, not just <10 s), P3/J9 (whole process group killed), RU4 (lost contact while polling), RU3.
- Criteria without tests: `close` sent to model and environment processes (tickets 40/41); remote polling uses short SSH calls, never a held connection (44); hash mismatch vs proposal flagged not verified (44 = RU6).

## Must-fix — FIXER B (model types the spec targets)
- SPEC must-fix 1: only control-policy can be a model process. Spec: "Observations follow the model type's declared inputs. Camera frames travel as encoded images." Make VLA and LLM planner model types run as model processes (local and remote), camera frames encoded as PNG in the protocol, the wrapper decoding them for act(observation).
- Story 33 / ticket 41: environment process supports only joint-velocity simulators; extend the protocol so an end-effector (VLA) simulator can run as an environment process with the testbed in the middle, so observation attacks (camera patches) and instruction attacks apply. A stub VLA simulator program in tests is enough.

## Must-fix — FIXER C (interview, UI, approvals)
- SPEC must-fix 2: stories 38 and 41 — on start-up failure the agent suggests a recipe fix as a new proposal showing old and new lines; after a mid-run crash its explanation points at the crash and suggests a fix. Never applied or retried on its own.
- Story 13: model locations and output folders from saved model records join allowed folders (persisted, not just in memory after Approve) — but listed on the proposal per B10.
- Story 47: missing job wall time on a scheduler machine must be refused at proposal time, not after Approve.
- Story 78: Cancel run for local process runs too (stops the processes) — U10 currently refuses it.
- Stories 48/49: the run interview must also cover a model on this computer (no remote machine).
- STANDARDS must-fix: run_interview.py:37,51 and ui/index.html:496 call built-in mock_sim "the simulator" — use "environment adapter" / "built-in mock_sim".
- B07: malformed model-records file or non-object answer → 502; return a clear 400 and don't block every interview.
- Missed mutations: U7 (old form id accepted), U11, I1, I4 (order must be enforced), I6, I11, I12 (changed model must not reuse old reports), I13, I14, I16, I17 (bad answers to check_answers), R4 (local reference model on a remote run).

## Judgement (to the user, not into code)
STANDARDS smells (duplicated SSH-call/upload/secret-filter code, scheduler string switches, `import secrets as random`, unused err_tail, attributes outside __init__, "registry file" naming); remote_files lists all leftovers not only large files; last_survey not persisted; /trace kept as alias; poll_interval/timeout runtime options; B13 login banner breaks scheduler detection; B09 ⚠ heuristic misses some path forms; B12 lost-contact message lacks the folder; folder pickers accept any path (warn?).

## For the user (changes a decided item)
- B05: hash cache keyed by path+size+mtime (decided Q13/Q4) returns a stale hash after a same-size, same-mtime swap. Option: add inode + ctime to the key (cheap, ctime can't be set by normal tools).
