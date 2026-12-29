# 108 · Expire sessions and revoke access

GitHub issue [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · [Spec](../../../spec/spec-71-aws-account-approval.md)

**What to build**

End access immediately when status or role changes. Cancel work and clean up temporary data.

**Blocked by** 107

**Status** Built locally, awaiting review. Tested with offline identities only. Live Cognito is unverified.

- [x] Warn before a 30-minute inactivity or eight-hour maximum timeout. Running work counts as activity within the maximum. Sign-out and expiry revoke the session, request cancellation and clear access to temporary data.
- [x] Suspend, reinstate or change roles through the admin page. Revoke all affected sessions and invalidate prior approvals, reviews and links. Require review on changed verified email and for a recreated identity.
- [x] Check multiple sessions and concurrent operations using local browser, HTTP, clock and worker fixtures. A password or authenticator reset alone never grants access.
