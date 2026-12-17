# 36: Chat agent writes the test request, behind the approval gate

**What to build:** A chat agent reads the user's context and the vulnerability database and writes a test request, choosing all or a subset of scenarios with a reason for each. The user sees the exact request and approves it; only the testbed's code can start the run (ADR 0004).

**Blocked by:** 19 (Scenario picker), 21 (Full report), 24 (Secrets)

**Status:** resolved

- [x] Tests use a scripted fake LLM
- [x] The agent's output is validated by the same schema as hand-written requests
- [x] No run starts before approval, whatever the agent outputs
- [x] The agent sees secret names and set/missing status only

## Comments

- `testbed/agent.py`: `ChatSession(llm)` runs the agent's tool loop; `ApprovalGate` holds proposals. The agent's tools are read-only: `list_model_types`, `list_vulnerabilities`, `secret_status` (set/missing only) and `propose_request`. Any other tool name gets an error result saying only the user's approval starts a run.
- A proposal goes through `validate_request` and the scenario picker, exactly as a hand-written request does, and must give `metadata.reasons` for every scenario that would run (with "all", every picked one). The gate adds `metadata.requested_by` and `proposed_at`, then keeps the exact JSON text and its sha256 digest.
- The gate: `approve(id, digest)` must carry the digest of the text the user was shown; `run(id)` runs that exact text and raises `NotApproved` otherwise. One approval starts one run, and a newer proposal needs its own approval. Approval text in the agent's reply or in the request's metadata has no effect (tested with four kinds of agent output).
- `AnthropicLLM` calls Claude (`claude-opus-5-5`, effort medium, server-side refusal fallback) with our own tool loop on the Messages API, since the gate and the tools live in the testbed. The API key comes only from the secrets file, under the name `config/agent-llm.json` gives (see ticket 37's comments: the LLM is now configuration), and the model never sees it. `anthropic` is not in requirements.txt: it is only needed for the real chat, and tests use the scripted fake. The adapter is tested with a fake client; it has not been run against the live API.
- `scripts/chat.py`: a terminal chat. It prints the exact request and an approval code (the first 8 characters of the digest); `approve <code>` runs it into `--out/<id>-<code>/`.
- Tests: `tests/test_chat_agent.py` (23), with a scripted fake LLM.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/25
