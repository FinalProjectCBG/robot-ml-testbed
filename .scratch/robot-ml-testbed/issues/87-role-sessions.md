# 87 · Enforce roles and isolate private sessions

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

A local operator can try the website with a fixed admin, moderator or user role. Each visitor has a private session. Account management belongs to [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71).

**Blocked by** None (can start immediately)

**Status** Built locally, under review

- [x] Enable the role-based website explicitly for local use. Keep the existing single-operator demo without plugin management.
- [x] Only the server selects the role. Enforce access to admin operations and private resources, including direct HTTP requests. Check origin and protect writes.
- [x] Separate simultaneous sessions and end access on expiry or session end. New run changes the conversation and keeps session resources.
- [x] Expose only authorized operations. Block arbitrary tool calls, server paths, recipes, secrets, remote endpoints and global settings. Verify all three roles through independent browser or HTTP clients.
