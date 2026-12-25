Title: Feature request: a conversation flow that keeps the agent on task

**Problem**
The chat agent is a general LLM. Nothing in the conversation keeps it to the testbed's job, so it can drift: answer unrelated questions, take on tasks it was not built for, or lose track of where the user is in setting up and running a test. With live models (for example Haiku through the claude-cli backend) this shows as wandering replies and repeated tries.

**Goal**
Design the flow of the conversation so the agent stays focused on the testbed's task:
- it only does what the testbed is for, and nothing else;
- when asked for something outside that, it says so plainly ("I'm not designed to do that; I can help you set up, run and debug a robot model test") and goes back to where the user was;
- it keeps its context: which machine, which model, which run, and which phase the user is in.

**One conversation, one main run**
Each conversation is for one main run. Starting a new run means starting a new conversation, so the agent's context (machine, model, run, phase) never mixes two runs. Follow-up work on the same run (debugging, a re-run with a fix) stays in its conversation.

**Probable phases**
1. **Setting:** connect to a machine, survey it, choose the folders it may look in.
2. **Model selection:** find and inspect the model to test, and its model type.
3. **Running:** the run interview, the proposal, approval, and following the run.
4. **Debugging:** read the report and the explanation, look at failures, propose fixes or a follow-up run.

**Open questions (to be grilled before it is built)**
- Are the phases enforced by the testbed (each phase allows only its own tools), or only guided by the system prompt?
- Can the user move back to an earlier phase, or skip one (for example, debug an old run straight away)?
- What exactly counts as off-task, and the exact wording of the refusal.
- How the current phase and its context (machine, model, run) are kept and shown to the user.
- How it works the same way across LLM backends (claude-cli, API, local models).
- How a new conversation is started for a new run (a "New run" button?), what carries over from the previous one (machine, folders), and how earlier conversations are found again.
- How to test it: scripted conversations that try to pull the agent off task, and checks that it refuses and keeps its place.

Local ticket: `.scratch/robot-ml-testbed/issues/56-keep-the-agent-on-task.md`

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

Design: [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md). Built in tickets [64](64-the-agent-knows-where-the-user-is.md), [65](65-status-line-above-the-chat.md), [66](66-off-task-requests-get-one-sentence.md), [67](67-one-model-type-on-one-machine.md), [68](68-a-changed-model-needs-the-users-word.md), [69](69-a-changed-hash-found-by-the-job-is-a-warning.md), [70](70-new-run-starts-a-new-conversation.md), [71](71-an-old-conversation-cannot-act-on-the-new-one.md) and [72](72-documents-match-the-conversation-flow.md).
