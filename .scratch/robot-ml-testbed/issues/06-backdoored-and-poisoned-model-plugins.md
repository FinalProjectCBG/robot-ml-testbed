# 06: Backdoored and poisoned model plugins

**What to build:** test plugins that run a backdoored model (misbehaves on a trigger) or a poisoned model (corrupted weights), compare it with a clean reference model, and record whether the testbed detects the misbehavior.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** ready-for-agent

- [ ] A backdoored variant of the model from ticket 03 can be run, with the trigger configurable
- [ ] A poisoned variant can be run
- [ ] The result record includes the unsafe-command rate under the backdoor trigger
- [ ] The result record states whether the misbehavior was detected, compared with the clean reference
