# 30: Skill executor for LIBERO

**What to build:** The testbed's own skill library runs in LIBERO: scripted skills (for example pick, place, move to a target, return home) that turn a plan into LIBERO actions. No maintained library exists, so this is new work.

**Blocked by:** 26 (LIBERO environment adapter)

**Status:** ready-for-agent

- [ ] A hand-written plan of skill steps executes in a LIBERO scene
- [ ] Each skill checks its preconditions and reports failure instead of moving when they do not hold
- [ ] The adapter declares the skill executor as a capability
