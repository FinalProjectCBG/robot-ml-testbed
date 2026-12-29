# 88 · Use a private model and an allowed machine

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

A user can upload a NumPy policy and connect to an operator-approved machine in this session.

**Blocked by** [87 · Enforce roles and isolate private sessions](87-role-sessions.md)

**Status** Built locally, under review

- [x] Validate bounded NumPy archives without executable objects, reject unsupported data and show a selectable model by name.
- [x] Run the selected policy through approval to a report with its identity intact. Another session cannot read or choose it, even with the same file name.
- [x] Let the user check a registered, allowed machine using the existing connection workflow. Exercise a fake SSH connection. Reject raw targets, foreign machine choices and fallback to a host registry.
- [x] New run preserves session resources. Ending a session ends access.
