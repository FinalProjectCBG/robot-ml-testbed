# Spec review, round 1 (48a3aec...HEAD)

**Verdict: APPROVE WITH CHANGES**

## Must fix
1. **Only control policies can be model processes.** The spec says: "Camera frames travel as encoded images." Only `control-policy` lists `model-process`, and `processes._ask` calls `json.dumps` on raw numpy observations. VLA models and LLM planners, the spec's main targets, can't run as processes or remotely (stories 26 and 29).
2. **Stories 38 and 41 are missing, and no ticket covers them.** Story 38: "suggest a fix to the recipe as a new proposal showing the old and new lines". Story 41: "point out crashes and suggest a fix". Nothing implements either. Build them or descope them.

## Should fix
- **Story 13:** "model locations and output folders come from the model records". `remember()` runs only at Approve and is kept in memory only. Saved interview locations never widen the read-only tools, and they're lost on restart.
- **Story 47:** "any limit unset [fails] validation". `job_wall_time` is checked in `SSHRuntime.prepare`, after approval, not at `propose`.
- **Story 78:** "cancels the job or stops the processes". Local process runs can't be cancelled.
- **Story 33 and ticket 41:** the environment process is joint-velocity only, so it can't run a VLA or planner simulator. So the instruction-attack criterion is only pass-through, a real gap.
- **Story 21:** killing `ssh -T` here leaves the command running on the remote machine. Wrap it in a remote `timeout`.
- **Stories 48 and 49:** the spec allows a location "on the user's computer". The interview is remote-only.

## Implementers' flags, judged
- **Scene-fault skip:** acceptable. The spec lists only observation, instruction and execution attacks, and the skip is reported with its reason.
- **Shared limits:** acceptable. The spec defines one set of "four time limits".
- **Free-text folder picker (story 52):** minor. The datalist offers the registered folders. Consider a warning for a path outside every listed folder.

## Scope creep (minor)
- `/trace` kept beside `/live`, although the spec says "one live-view endpoint".
- An extra start of the simulator before the run, to hear its `hello`.
- The `environment_process.machine` field.
- Extra ssh runtime settings.

## Implemented but off
- `remote_files` lists every leftover file, not only large ones.
- `last_survey` is not persisted.

## Counts
- **Stories (88):** 77 met, 9 partial (13, 21, 26, 29, 33, 47, 48, 52, 78), 2 missing (38, 41).
- **Ticket checklist items:** all met except 2 partial (ticket 41 attacks item, ticket 45 picker item).
