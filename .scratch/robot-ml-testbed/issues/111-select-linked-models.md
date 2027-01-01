# 111 · Review a public model link before approval

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Let a tester select a supported Hugging Face or GitHub checkpoint or a named model. Show the revision and size without fetching weights.

**Blocked by** None (can start immediately)

**Status** Built locally, awaiting review. Workspace tests used offline Hugging Face and GitHub responses to check model selection and revision pinning. Live provider access remains unverified.

- [x] Use safe provider metadata only for repository, folder and file links. Reject unsafe URLs, credentials, restricted sources, unbounded sizes, unsupported formats and remote code. Support SmolVLA, compatible Transformers planners and NumPy policies. Explain ambiguous or missing adapters and ask only when several checkpoints qualify.
- [x] In the shared Workspace offer named models and link selection by chat and manual controls, preserving other answers. Keep existing private 4 MiB upload rules. Do not expose or require operator paths, commands or machines.
- [x] Keep exact provider, revision, required files and size pinned in the reviewed selection. Update explicitly and invalidate stale approval. Check against offline provider fixtures. Preserve the shared execution block.
