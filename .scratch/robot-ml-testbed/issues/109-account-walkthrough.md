# 109 · Verify the lab walkthrough and AWS readiness

GitHub issue [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · [Spec](../../../spec/spec-71-aws-account-approval.md)

**What to build**

Give the operator a reproducible local demonstration and document how to check the student account safely.

**Blocked by** 108

**Status** Built locally, awaiting review. Tested with offline identities only. Live Cognito is unverified.

- [x] Run the full browser flow with an offline provider, multiple roles, admin review, privilege loss, cancellation, isolation blocks and a durable log. Cover unavailable authentication and the split from private local modes.
- [x] Document configuration for hosted sign-in, required permissions, callback and sign-out handling, recovery, restrictions, cost checks and expiry. No paid messages, premium services, new infrastructure or live changes.
- [x] Record the outcomes and limits of read-only readiness checks. Keep cloud enrollment and delivery unverified until separately authorized and tested.
