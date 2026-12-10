# 42: Register remote machines; survey them and look inside them read-only

**What to build:** Register a remote machine by its `~/.ssh/config` host alias. Check whether it can be reached, run a machine survey, and give the chat agent read-only tools that work only inside model locations and output folders. Add a Machines panel to the chat UI.

**Spec:** `spec-remote-machines.md`. User stories: 1–14.

**Blocked by:** none (it can be built alongside 40 and 41)

**Status:** open

- [ ] A remote machine entry, in the config file, holds:
  - [ ] a name and a host alias;
  - [ ] the Python to use;
  - [ ] an optional scheduler override;
  - [ ] an optional `identity_secret`;
  - [ ] parent folders allowed for discovery.
- [ ] The testbed never reads key files or types passwords.
- [ ] The connection check uses batch-mode SSH and reports one of three states: connected, needs login (with the `ssh <name>` hint) or unreachable.
- [ ] The machine survey reports GPUs, the scheduler (Slurm or none), container tools, and whether the remote Python has numpy. A missing numpy is reported clearly.
- [ ] The agent has four read-only tools: list a folder, find files by pattern, inspect a model file (without loading it), and run the survey.
  - [ ] They refuse paths outside model locations, output folders and the listed parent folders, after resolving symlinks and `..`.
- [ ] In the chat, each tool call shows as a quiet, collapsible line with what it returned.
- [ ] A Machines panel opens from the header. It shows each machine's status, its last survey and its folders, with a **Survey again** button.
- [ ] Tests at the chat UI's API with a scripted LLM and the fake remote machine (fake `ssh`). They include escapes through symlinks and `..`.
