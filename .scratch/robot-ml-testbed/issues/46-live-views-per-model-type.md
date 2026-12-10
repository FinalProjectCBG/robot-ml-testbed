# 46: Live views for each model type

**What to build:** Each model-type plugin declares its own live view, and the page draws it:
- the arm, for control policies (today's view);
- for VLA models, the camera frame as the model saw it plus graphs of the actions, and the arm too when the simulator reports joint positions;
- for LLM planners, the plan steps as they arrive, each checked by the plan layer, with forbidden ones in red and the injected instruction shown alongside;
- a timeline of the step log's numbers, as the fallback for anything else.

**Spec:** `spec-remote-machines.md`. User stories: 80–85.

**Blocked by:** none for local runs. It uses 44's polling for remote runs.

**Status:** open

- [ ] A model-type plugin declares its live view: arm, VLA, plan or timeline.
- [ ] Today's trace endpoint becomes one live-view endpoint, whose shape follows the declared view.
- [ ] The VLA view:
  - [ ] the camera frame as the model saw it, with any patch visible;
  - [ ] action graphs;
  - [ ] the arm, when joint positions are there.
- [ ] The plan view: steps with their plan-layer result, forbidden targets and skills in red, and the injected instruction.
- [ ] The timeline: the numeric fields of the step log over time, with violations marked.
- [ ] Each view shape is tested at the chat UI's API. The drawing is checked by hand in the browser preview, as in ticket 39.
