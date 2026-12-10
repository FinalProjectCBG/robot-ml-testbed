# Round 2 standards review (48a3aec...HEAD, focus 6dde35b^...HEAD)

Standards: GLOSSARY.md and ADRs 0004-0006 (no CLAUDE.md, CONTRIBUTING or linter config). The ADRs are kept.

## MUST-FIX (1)
1. remote_runs.py `_follow`: "it was cancelled, but may still be in the queue". GLOSSARY "Scheduler" says to avoid "queue (for the system)". Say "may still be queued in Slurm".

## JUDGEMENT (9)
1. **Shotgun Surgery / stale text** (worst finding). The fingerprint key became CACHE_KEY (size, mtime, inode, ctime) and was updated in 4 files, but 2 places were missed. agent.py:425 tells the user on the proposal card "identified by its fingerprint (path, size, modification time)", and machines.py:192 has the docstring "(real path, size, modification time)".
2. **Duplicated Code**: the "path inside folder" test now exists 4 times: agent.py:369 `_joins_read_folders`, commands.py:86, remote_read.inside, and the reversed `holds = lambda` in remote_read.too_wide..
3. **Duplicated Code**: the same "contains the value of the secret ... never put a secret's value in ..." refusal appears in commands.py:111, agent.py:318 and agent.py:614..
4. **Duplicated Code / hidden coupling**: the digest in `CODE_CHECK` (remote) and in `code_digest` (local) must match byte for byte, and no test pins them together.
5. **Divergent Change**: remote_job now starts two ways. `_job_call` runs it through CODE_CHECK's runpy, in the same Python. The batch script runs CODE_CHECK and then execs a second Python with PYTHONPATH. Commit 9acf5fd says "in the same Python that runs the job"..
6. **Mysterious Name / Primitive Obsession**: fingerprint `"inode"` is "dev:ino" for a file but a sha256 of names and inodes for a folder.
7. **Message Chains**: `(self.machines or {}).get(model["machine"])` appears 4 times in ApprovalGate and is looked up twice in one `propose`.
8. **Feature Envy**: processes.py `started._kill()` reaches into JsonLinesProcess's private method..
9. **Duplicated Code**: the PNG data-URL regex is in chat_ui.py `PNG_FRAME` and again in index.html..

## Round-1 triaged items the fixes made worse
- machines.py `call` adds a third copy of Popen + killpg + communicate (the "duplicated SSH-call code" item).
- `self.code_check` is one more attribute set outside `__init__` in MachineJob.
- `ALIVE` (remote_job.py) beside `ENDED` (remote_runs.py) splits the Slurm state lists across two modules (the "scheduler string switches" item). `_follow` now also branches on `"unknown"` and `"gone"`.
- named_in adds a fourth `len(value) >= MIN_LENGTH` secret filter (commands.py:214 and machines.py:296 still filter inline).
