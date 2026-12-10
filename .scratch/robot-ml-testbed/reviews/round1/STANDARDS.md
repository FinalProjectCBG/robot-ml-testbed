# Standards review, round 1 (diff 48a3aec...HEAD)

## Must-fix (documented standard breached)

1. **testbed/machines.py:152** `self.read("fingerprint", path, folders=[path])`. ADR 0005 says read-only looks happen "only inside the model locations and output folders the user has chosen". This one makes the folder check trivially true. It runs from `ApprovalGate.propose` (agent.py:290, 309) on whatever path the agent's request names, before approval and before `remember` (chat_ui.py:227). The agent then gets an existence and size oracle through the proposal warnings.
2. **testbed/run_interview.py:37, 51** (UI label and agent-facing text) and **testbed/ui/index.html:496** (`Starting the model and simulator`). The glossary says not to use "simulator" for the adapter itself, and ADR 0006 calls mock_sim an environment adapter. Use "built-in environment adapter" and "environment process".

## Judgement (smells)

3. **Duplicated Code: ssh runner.** machines.py:76, 113 and 136 each repeat tempdir, then `_ssh`, then `Popen/run(ssh+["sh -c "+quote])`. ssh.py:267-278 `_call` and remote_runs.py:98-105 `_call` produce the same "cannot reach… over SSH" and "the {what} on X failed" messages.
4. **Duplicated Code: upload.** `REMOTE_ROOT` is defined in both ssh.py:50 and remote_runs.py:39, and remote_runs.py:123 hardcodes the same path again. The tar and stage-then-mv upload script appears in both ssh.py:283-303 and remote_runs.py:126-135. ssh.py:357 repeats `_code_id` from line 331.
5. **Feature Envy.** remote_runs.py:121-122 calls `self.runtime._code_files()` and `._code_id()`, which are private. `blank_secrets` (machines.py:231) only uses secret_store, so it belongs in secrets.py. run_interview.py:280 `scheduler_of` reads the machine's internals.
6. **Duplicated Code: secret filter.** `len(v) >= MIN_LENGTH` over `read_all()` appears at machines.py:233 and commands.py:111 and 194.
7. **Duplicated Code: small helpers.**
   - stderr tail: processes.py:120-128 and remote_job.py:280-287, with a bare `2000` at ssh.py:273, machines.py:132/146 and remote_job.py:182.
   - name sanitiser: processes.py:183 and remote_job.py:62.
   - atomic write: remote_job.py:40/97 and run_interview.py:78.
   - `_positive`: ssh.py:59, run_interview.py:87 and processes.py:49.
8. **Repeated Switches / Primitive Obsession.**
   - Scheduler strings `"slurm"`/`"none"`/None are tested at ssh.py:204-213, remote_runs.py:177/222/267, run_interview.py:132/303 and machines.py:198/210.
   - Stage literals at remote_runs.py:244/246 ignore `DONE`/`FAILED` from remote_job.py:37.
   - The `proposal.fetch` branch repeats at chat_ui.py:162/193.
9. **Message Chains / Refused Bequest.** request.py:863 `getattr(runtime,"remote_job",False)`; 884-890 has three `run()` signatures; 894/954/961 reach through `runtime.job.*`.
10. **Mysterious Name.** remote_runs.py:28 `import secrets as random` sits next to `secret_store`.
11. **Speculative Generality.** remote_job.py:277 `err_tail` is never read locally.
12. **Data Clumps.** remote_runs.py:217 `_follow(configs, names, live_root, stage, cancel, model)` and the `MachineJob` constructor (line 85).
13. **Attributes outside `__init__`.** remote_runs.py:123 `self.code` and :169 `live_shown`. agent.py:409 sets `gate.machines` from outside.
14. **Naming.** "registry file" at agent.py:265 and request.py:778 for the machines config clashes with the glossary's Model registry and its "registry (for vulnerabilities)" avoid entry.

Checked and clean: remote-side imports (stdlib and numpy only), no secret written to job.json, and remote output marked untrusted and blanked (ADR 0005).
