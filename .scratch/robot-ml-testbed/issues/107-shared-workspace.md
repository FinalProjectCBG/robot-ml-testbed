# 107 · Enforce account roles in Workspace and Add plugin

GitHub issue [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · [Spec](../../../spec/spec-71-aws-account-approval.md)

**What to build**

Use the approved account on every page, operation and file link. Separate private work from shared plugins.

**Blocked by** 106

**Status** Built locally, awaiting review. Tested with offline identities only. Live Cognito is unverified.

- [x] Check user, moderator and admin permissions on every request and at activation. Protect all links and evidence by session. Hide operator tools, machine details, backend credentials and direct connections.
- [x] Share enabled plugin metadata. Allow only the appropriate roles to review packages. Require a worker isolated from accounts, credentials, other sessions and backend services before executable testing or enabling code. Show the reason while unavailable.
- [x] Exercise direct links, forged roles, separate visitors, local operator regressions, safe data-only operations and shared-mode execution blocks through the public website and HTTP.
