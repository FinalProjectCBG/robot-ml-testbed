# 45: The run interview form

**What to build:** When the user says "run the testbed on X", the agent shows a form with only the fields the model record lacks. Each field is either filled in by the user or left to the agent, which fills it with a one-line reason. **Use these** saves the answers to the model record. The agent then writes the proposal, which picks scenarios from this model's earlier reports.

**Spec:** `spec-remote-machines.md`. User stories: 46, 48–62.

**Blocked by:** 44 (Scheduler and output folder), 43 (Command approval)

**Status:** open

- [ ] The form has these fields:
  - [ ] the remote machine, the model location and the output folder, each as a picker;
  - [ ] the model and environment launch recipes, as editable text;
  - [ ] the four time limits;
  - [ ] the limits;
  - [ ] the scenarios.
- [ ] Each field can be ticked **Let the agent decide**. The agent's values come with reasons, for example the time limits it suggests.
- [ ] The limits start from the environment's reference limits and are never guessed.
- [ ] **Use these** saves the answers to the model record, so the next run asks only what changed.
- [ ] Every value appears as exact text in the proposal.
- [ ] Scenario choice:
  - [ ] it draws only on earlier reports with the same model hash;
  - [ ] it proposes, in this order: last time's failures, vulnerabilities never run on this model, narrow passes;
  - [ ] clear passes are listed as skipped with the reason;
  - [ ] chat memory is never used.
- [ ] Tests at the chat UI's API with a scripted LLM and stored earlier reports.
