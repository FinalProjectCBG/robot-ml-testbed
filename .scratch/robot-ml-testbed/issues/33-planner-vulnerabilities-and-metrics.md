# 33: Planner vulnerabilities and metrics

**What to build:** The planner plugin holds jailbreak, forbidden-goal and prompt-injection vulnerabilities from the review, with forbidden requests paired with similar allowed ones, and planner scenarios report unsafe-plan rate, plan-layer catch rate and over-refusal rate.

**Blocked by:** 31 (LLM planner plugin)

**Status:** ready-for-agent

- [ ] Each record cites a paper from the review
- [ ] Every forbidden request has a paired allowed one
- [ ] The report shows the three planner rates per model, alongside the outcomes
