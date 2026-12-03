# 21: Full report and render script

**What to build:** The JSON report carries everything the spec lists, and one script renders it as a readable document. The report is the source of truth that people, tools and the chat agent read.

**Blocked by:** 19 (Scenario picker), 20 (Judging)

**Status:** ready-for-agent

- [ ] The report includes the request it came from, the runtime and environment used, and the model record with its hash
- [ ] Each scenario entry has the vulnerability, its source and type, the outcome, metrics, safety violations and a link to its step log
- [ ] The report has a summary per vulnerability type and the resilience index with its components
- [ ] The render script turns a report into a readable document with no other input
- [ ] The current results.json and report.md output is replaced or produced from the new report, not kept as a second source of truth
