# 105 · Request access through Cognito

GitHub issue [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · [Spec](../../../spec/spec-71-aws-account-approval.md)

**What to build**

Reach a private status page via Cognito’s hosted login. Offer a separate, clearly labeled offline demonstration.

**Blocked by** None

**Status** Built locally, awaiting review. Tested with offline identities only. Live Cognito is unverified.

- [x] Use a hosted username and password flow, verified recovery email and required authenticator app. Bind the identity to a verified issuer and subject. Validate callbacks and never put credentials in the backend account store, requests to chat, reports or logs.
- [x] On the lab network collect one short reason per applicant. Rate-limit duplicate requests and show pending status. A pending visitor cannot use protected pages, operations or files.
- [x] Use a separate offline provider for the local browser walkthrough. Verify failed callbacks and that shared mode never switches to the demo provider.
