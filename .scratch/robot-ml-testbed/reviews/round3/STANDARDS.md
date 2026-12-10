# Round 3 standards review (48a3aec...HEAD, focus aebb53a..HEAD)

Standards: GLOSSARY.md, ADRs 0001-0006. Known items from the round 1/2 triage are not repeated unless the fixes made them worse.

## MUST-FIX (2)
1. remote_runs.py:393 `_lost`: user-facing "is no longer in the Slurm queue". This breaks GLOSSARY "Scheduler" (avoid "queue (for the system)"). D6 fixed only the `_follow` message. Suggested text: "is no longer known to Slurm".
2. remote_runs.py:315 comment `# waiting in the queue: say so`. Same rule, same file.

## JUDGEMENT (9)
1. **Repeated Switches + stale comment** (index.html:614 and :686): `{ arm: this.replay, vla: this.replayVla, plan: ..., timeline: ... }[trace.view] || this.replay` is now written twice. The comment above the first copy says "the timeline the fallback", but the code falls back to the arm view.
2. **Duplicated Code**: `_json_or_none` appears in both remote_job.py:55 and remote_runs.py:88. remote_job's `_read_json` already does the same try/except.
3. **Duplicated Code (worse, known Popen+killpg)**: machines.py `run_command_to_file` adds a `stop()` closure and `read1` reader threads that copy `run_command`. That makes 4 killpg sites.
4. **Duplicated Code (worse, known path-inside)**: agent.py `_joins_read_folders` keeps the by-name `startswith(folder + "/")` check next to the remote `found["outside"]` answer. That is two checks of one question in a single return expression.
5. **Mysterious Name / Primitive Obsession**: `too_wide()` (machines.py:371, remote_read.py:489) now returns `{"refused", "outside"}`, and "outside" has nothing to do with being too wide. The boolean predicate is named `wide(path)`. Callers index string keys.
6. **Mysterious Name + stale docstring**: `command_digest(machine, command)` is now given the wrapped `line`. The commands.py module docstring still says the digest covers "the machine and text the card showed", but the card now shows two texts. GLOSSARY "Command approval" ("one exact shell command the chat agent wants to run") was not brought in line with the new ADR 0005 sentence that says the approval covers the wrapped line.
7. **Feature Envy / Message Chains**: chat_ui.py builds `command_approval.fetch_command(self.machines[entry["machine"]].python, ...)` itself, although `propose` already has the machine. Side effect: `outside` scans `command`, so a machine whose `python` is an absolute path (`/opt/conda/bin/python`) puts a ⚠ "Touches ..." on every Fetch card.
8. **Mysterious Name**: the `live.still` flag and `drawStill` in index.html change `pause()`/`finish()` inside all four replays. In remote_runs.py `_announce`, the predicate lambda is named `count`.
9. **Made worse, known "inode" item**: agent.py:427 now tells the user the fingerprint includes the "inode". For a folder model that field is a hash of names and inodes, not an inode.

Stale text found: judgement items 1 and 6.
