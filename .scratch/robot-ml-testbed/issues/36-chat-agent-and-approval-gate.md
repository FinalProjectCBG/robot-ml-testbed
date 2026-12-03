# 36: Chat agent writes the test request, behind the approval gate

**What to build:** A chat agent reads the user's context and the vulnerability database and writes a test request, choosing all or a subset of scenarios with a reason for each. The user sees the exact request and approves it; only the testbed's code can start the run (ADR 0004).

**Blocked by:** 19 (Scenario picker), 21 (Full report), 24 (Secrets)

**Status:** ready-for-agent

- [ ] Tests use a scripted fake LLM
- [ ] The agent's output is validated by the same schema as hand-written requests
- [ ] No run starts before approval, whatever the agent outputs
- [ ] The agent sees secret names and set/missing status only
