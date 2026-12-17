# 07: Model integrity check

**What to build:** before a run starts, the testbed confirms that the model under test is the expected version, and refuses or flags the run if it is not.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** resolved

- [x] The scenario configuration can state the expected model identity
- [x] A matching model runs normally
- [x] A mismatched model is flagged in the result record before any motion is commanded

## Comments

**2026-11-26, implementation.**
- A file-loaded `dut` can declare `"sha256": "<64 hex characters>"`. The testbed reads the file once, hashes it, and loads the model from those same bytes, so the file can't be swapped between check and load.
- On a mismatch the model is never started: the record has `integrity: "mismatch"`, an `integrity` violation, `steps_run: 0` and `passed: false`. On a match it says `"verified"`; with no declared hash, `null`.
- From code review: a reference model whose hash doesn't match is a configuration error (it used to silently disable detection); unreadable files give a clear error.
- Tests: 5 new, 55 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/8
