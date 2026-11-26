# 03: Plug in a real model behind the common interface

**What to build:** one real ML model (perception or control) runs through the same scenario as the stand-ins, treated as a black box behind the common model interface.

**Blocked by:** 02 (Tracer bullet)

**Status:** ready-for-agent

- [ ] The common model interface is defined: what goes in, what comes out, how the testbed starts and stops the model
- [ ] One real model runs a scenario and produces a result record
- [ ] Switching between a stand-in and the real model is a configuration change only
- [ ] The stand-in tests from ticket 02 still pass
