# 28: OpenVLA as the second VLA

**What to build:** OpenVLA (its LIBERO fine-tunes) runs the same scenarios as SmolVLA, in its own runtime environment because of its pinned PyTorch version, showing the plugin is generic within the type.

**Blocked by:** 27 (VLA plugin with SmolVLA)

**Status:** ready-for-agent

- [ ] OpenVLA runs the same request as SmolVLA with no change to the VLA plugin's code
- [ ] Its runtime environment is separate from SmolVLA's and LIBERO's where versions conflict
- [ ] One report compares both VLAs

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/40
