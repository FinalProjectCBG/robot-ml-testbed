# 35: Hardware-ready scenarios

**What to build:** The VLA and planner scenarios are checked against a placeholder hardware adapter that reports "not connected", so they are ready to run unchanged once the lab rig exists. Old tickets 14 and 15 continue from here.

**Blocked by:** 29 (VLA vulnerabilities), 33 (Planner vulnerabilities)

**Status:** ready-for-agent

- [ ] Requests at the hardware level validate and are picked against the placeholder adapter
- [ ] Running them reports "not connected" as an error outcome, not a crash
- [ ] Hardware runs require the containment from spec v1 before the adapter will start

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/47
