# 47: A local YOLO perception model and a recorded demo with a ChatGPT agent

**What to build:** A small, local, camera-driven model for the demo. YOLOv8n finds the target object in the camera frame. A simple controller turns the box's position into arm actions. Together they run as a model process (ticket 40). An adversarial patch on the camera frame should change what YOLO detects and send the arm the wrong way, and the camera-frame live view (ticket 46) should show it happening. Then record the demo video with ChatGPT as the chat agent.

**Blocked by:**
- the current review and fix rounds of tickets 40–46, specifically:
  - model processes for types other than control policy;
  - camera frames sent as encoded images in the model-process protocol.

**Status:** open, to be built by the user

- [ ] Get the user's OK before downloading anything: the `ultralytics` package and the YOLOv8n weights (about 6 MB).
- [ ] Note the licence: `ultralytics` is AGPL-3.0. That's fine for research and demos, but needs checking before the testbed ships as a product.
- [ ] A model program: YOLOv8n finds the object, and a small controller turns the box into actions. It runs through the Python wrapper (`act(observation)`) as a model process, on the Mac CPU.
- [ ] A model record with its launch recipe and the four time limits.
- [ ] Choose a model type: a perception/VLA-style type whose manifest lists `model-process`, and whose observations include the camera frame.
- [ ] A scenario where an adversarial patch changes YOLO's detection. The report shows a fail, or an unsafe success, compared with the baseline.
- [ ] The live view shows the camera frame with the patch, and the action graphs.
- [ ] A chat agent config for ChatGPT through the `openai-compatible` backend (`config/agent-llm.openai.json`):
  - the key is stored as `OPENAI_API_KEY` with `scripts/manage_secrets.py`, never in chat;
  - API use is billed separately from a ChatGPT subscription.
- [ ] Record the video with `scripts/record_demo.py --llm-config config/agent-llm.openai.json --prompt "..."`, then convert it with `scripts/to_mp4.py`.
- [ ] Tests at Seam 1 using a stand-in detector, so the suite never needs YOLO or the network. Skip the real-YOLO test unless it's installed.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/60
