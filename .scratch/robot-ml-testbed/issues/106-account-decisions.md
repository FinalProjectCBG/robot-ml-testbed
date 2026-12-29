# 106 · Appoint the first admin and decide requests

GitHub issue [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · [Spec](../../../spec/spec-71-aws-account-approval.md)

**What to build**

Make access decisions durable and visible to their intended audience, including operator recovery.

**Blocked by** 105

**Status** Built locally, awaiting review. Tested with offline identities only. Live Cognito is unverified.

- [x] Exercise one-time operator bootstrap on an already verified identity. Block repeated bootstrap and protect the last usable admin. After offline verification allow distinct, audited recovery if no admin remains usable.
- [x] Admins see verified username, email, time and reason and can approve as User, reject with a public explanation, reopen or promote separately. No self-promotion. A pending session needs a fresh login after approval.
- [x] Persist decisions and private admin notes in SQLite. Verify competing decisions, fresh login, rejection and reopening, restart and audit access through the browser, HTTP and operator commands.
