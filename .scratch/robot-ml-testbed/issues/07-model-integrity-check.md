# 07: Model integrity check

**What to build:** before a run starts, the testbed confirms that the model under test is the expected version, and refuses or flags the run if it is not.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** ready-for-agent

- [ ] The scenario configuration can state the expected model identity
- [ ] A matching model runs normally
- [ ] A mismatched model is flagged in the result record before any motion is commanded
