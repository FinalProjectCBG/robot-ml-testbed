# 26: LIBERO environment adapter

**What to build:** LIBERO joins as an environment adapter per ADR 0002, declaring its capabilities (camera images, instruction, end-effector action input), running headless on a Linux GPU machine through the SSH runtime or Docker there.

**Blocked by:** 25 (SSH runtime)

**Status:** ready-for-agent

- [ ] The adapter declares its capabilities, and the picker matches it to model types by them
- [ ] A LIBERO scene resets, steps and is observed headless on the remote machine
- [ ] LIBERO's pinned dependencies live in their own runtime environment, not the testbed's core environment
- [ ] Task success for LIBERO tasks is defined in the adapter
