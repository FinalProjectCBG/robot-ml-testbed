# 37: Agent explains the finished report

**What to build:** After an approved run finishes, the agent reads the JSON report and explains the results to the user.

**Blocked by:** 36 (Chat agent)

**Status:** resolved

Changed by ticket 62 (2026-12-24, [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D5): the explanation itself no longer names every scenario and every skipped vulnerability. The agent is asked for what failed, why it matters and what is uncertain, in about five sentences. The guarantee stays in code, but whatever the explanation doesn't name is now in a separate list under it, with its outcome or reason, instead of being added to the text. Failures and crashes in that list are in sight on the page; passes and skipped vulnerabilities are folded. `scripts/chat.py` prints the whole list below the explanation. Settled by Dekel; spec 32 (Q1) asks shshalom to approve it.

- [x] Tested with a scripted fake LLM reading a known report
- [x] The explanation refers to scenarios and outcomes in the report, including skipped ones

## Comments

- `ChatSession.explain(report)` (a dict, report.json or its folder) continues the same conversation: the testbed sends the agent a digest of the report and asks for an explanation. The digest (`report_digest`) holds, for the baseline and each scenario: outcome, error, sources, the vulnerability's failure definition and whether it was met, unsafe-command count and rate, the EAST outcome and the first three violations. It also holds skipped items with reasons, the summary, notes, resilience (index, components, warnings) and the request's reasons. Step logs stay out.
- The guarantee lives in code: any scenario or skipped vulnerability the explanation does not name (as a whole name) is appended from the report, with its outcome or reason.
- `scripts/chat.py` prints the explanation after an approved run.
- Tests: `tests/test_explain_report.py` (7). The known report is the poisoned policy against every control-policy scenario; one fake LLM writes only from the digest it is given, so the tests show the digest is enough to name every scenario, outcome and skipped item.
- Also in this change (user request): the agent's LLM is configuration. `config/agent-llm.json` names the backend, the model and the secret that holds the API key, never the key itself. `load_llm` reads the key only from the secrets file, with no fallback to other credentials on the machine, and `register_llm_backend` adds providers. `scripts/chat.py --llm-config` picks another file.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/26
