## Summary

```text
push or pull request
├── pytest on Python 3.9
└── pytest on Python 3.12
manual dispatch
└── same matrix plus three Docker integrations
```

Run pytest on Ubuntu with pip caching and read-only repository access. Keep the fake CLI and SSH machines independent of settings and tools on the runner. The manual job builds a fake SSH and Slurm server and fails if any required integration skips.

This branch includes the first-run guide and test dependencies from #31, plus the disconnected hardware adapter and regression tests in `tests/test_hardware.py` from #47. The adapter selects VLA and planner scenarios and reports a connection error before a model or job starts.

Refs #27. PR documentation rules and branch protection remain open.

## Evidence

- **Before** — [The first PR run](https://github.com/shay7210/robot-ml-testbed/actions/runs/50335821029) failed on both Python versions. The temporary `test_ci_detects_failure` raised the intended assertion. Six more tests exposed runner-dependent assumptions in the CLI and fake SSH fixtures.
- **After** — Removed the temporary test, isolated the fixtures and fixed cleanup for detached test processes on Linux. [PR checks](https://github.com/shay7210/robot-ml-testbed/actions/runs/50341851521) and [push checks](https://github.com/shay7210/robot-ml-testbed/actions/runs/50341841211) passed on both versions with 881 passed and 11 skipped per job, including `test_disconnected_hardware_never_contacts_a_registered_machine`.

Local verification on macOS passed 885 tests with seven skips on each Python version. A separate Chrome run passed all 15 browser tests. The four additional Ubuntu skips cover case-insensitive filesystems.

Docker stayed off in automatic jobs. Local stand-ins verified that missing, skipped and failing Docker tests make the manual job fail. Live Docker and real lab machines were outside this run.

## Merge Danger

**Door:** two-way

**Blast Radius:** repository

Pushes to an open PR use runner time for both events. The hardware adapter stays disconnected. On Linux, the fallback for detached test processes checks only the current user's processes inside the test directory. A child that detaches and leaves that directory falls outside this lookup.

The simulated SSH hang-up test exercises the Python watchdog. With the runner's GNU `timeout` on the fake machine's path, the command continued after the simulated hang-up. The suite also checks timeout expiry with a stand-in. Real SSH hang-ups with GNU `timeout` need separate investigation. This PR leaves command execution unchanged.

