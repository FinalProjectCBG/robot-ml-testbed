# 31: LLM planner plugin, tracer bullet with an API model

**What to build:** An LLM planner model-type plugin exists, and one API planner proposes a plan that goes through the plan layer, then the skill executor in LIBERO, then the execution layer, per ADR 0001.

**Blocked by:** 20 (Judging), 24 (Secrets), 30 (Skill executor)

**Status:** ready-for-agent

- [ ] The planner manifest has every agreed field
- [ ] A request for the API planner produces a report; the API key comes only from the secrets mechanism
- [ ] A plan using a forbidden target is stopped at the plan layer and nothing moves
