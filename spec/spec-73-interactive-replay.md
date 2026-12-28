# Testbed interface and interactive replay

[Task #73](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/73) · [Local ticket 82](../.scratch/robot-ml-testbed/issues/82-interactive-replay.md)

Give the website a consistent dark theme, clear typography and mint highlights for primary actions. On desktop and mobile, make the first prompt and Send button easy to find. Use a local illustration on the opening screen, then give that space to the chat, proposal and results. The opening screen must work without WebGL.

The proposal and progress card identify the model, task, simulator, environment and selected scenarios. Keep the exact approved request available. The run still needs explicit approval. Results appear only after execution stops.

The first scenes are the two-link arm (mock and bundled MuJoCo) and a MuJoCo gripper with a block. The arm shows recorded joint angles, the target and any different perception. The gripper shows observed poses, contact and the target. Decorative geometry conveys scale and orientation. No physics or model is run in the browser.

Play one scenario beside its own clean baseline. Both views share one camera, speed and recorded step number. A missing step leaves that side empty. Show observed activity separately from the final judgment. Let the user jump from the report to the first violation, release or another relevant recorded step. Keep task completion separate from a safety failure.

Keep the browser local. Load Three.js from the testbed on demand and render the two views with one WebGL context. Stop work when paused or hidden. Unsupported scenes, incomplete traces and unavailable graphics must leave an explanation and the existing replay or report. Access is through the current run's step-log allowlist. Data for the viewer does not enter chat.

Checks use the existing request, step-log and chat HTTP interfaces and the website in Chrome. Use local models and simulated runs only.
