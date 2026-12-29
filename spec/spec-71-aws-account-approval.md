# AWS sign-in and account approval

[GitHub task #71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71) · Approved design · Implementation separate

## Problem statement

The operator currently starts a website with a single role for everyone who opens it. A shared installation needs to identify each visitor, let an admin grant or withdraw access, and keep private work separate. The lab must be able to demonstrate account decisions without paying for cloud hosting or exposing backend credentials to plugin code.

## Solution

Use Amazon Cognito for identity and the existing backend for access decisions. Anyone on the lab network with a verified email can request access. Only an approved account with a fresh authenticated session can enter Workspace. Keep the budget at **$0 out of pocket**.

| Stage | What the person sees | Available actions |
| --- | --- | --- |
| Signed out | Sign in or request access | Open Cognito’s hosted page |
| Verified applicant | Request form | Give a short reason, submit once, sign out |
| Pending | Request status | Check status or sign out |
| Rejected | Decision and short applicant-facing reason | Sign out. Only an admin can reopen the request |
| Approved, awaiting fresh login | Invitation to sign in again | Complete a new login with an authenticator |
| Approved and signed in | Workspace and permitted tools | Act within the assigned role |
| Suspended | Access suspended | Sign out. An admin must reinstate access |

## User stories

1. As an applicant I can register with a username, password and verified email so that I can identify myself and recover access.
2. As an applicant I can submit a short reason and see a decision without sending any personal details through chat.
3. As a rejected applicant I can see the explanation intended for me while staff notes remain private.
4. As an admin I can review the verified username, email, request time and reason before deciding.
5. As an admin I can reopen a rejected request without losing the first decision.
6. As an approved user I can sign in with an authenticator and use my own private session.
7. As a user I can upload a supported model, choose enabled plugins and approve my own proposed tests when an isolated worker is available.
8. As a moderator I can review attack and simulator packages and enable them when execution is isolated.
9. As an admin I can also manage reusable tasks, environments, allowed attack type names and account roles.
10. As an admin I can suspend an account or change its role and know that old sessions cannot continue exercising earlier permissions.
11. As an admin I can review who took an account action, when and why after a restart.
12. As the operator I can appoint the first admin, recover a locked-out lab and demonstrate the workflow offline without granting access to the shared installation.
13. As a tester I can see which actions need an isolated worker and why they are unavailable.
14. As a user I receive a warning before my temporary work expires.

## Implementation decisions

### Identity and access

- Keep the backend on the lab network. Use [Cognito’s hosted sign-in](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools.html) with a username, password, verified recovery email and [authenticator app](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-mfa-totp.html) for everyone. Use the authorization code flow with PKCE. The backend validates the response and keys each account by the verified issuer and [subject](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-the-id-token.html).
- The browser cannot choose a role or supply an approval decision as its own authority. Rate-limit submissions and allow one pending request per identity. Require a short access reason. Show status on the website without additional notification emails.
- Every initial approval grants **User**. Promotion to **Moderator** or **Admin** is a separate audited decision. Prevent self-promotion and removal or suspension of the last usable admin. Require fresh authentication after approval, reinstatement or a role change. A pending session never gains Workspace permissions.
- Store accounts, access decisions and audit history in a local SQLite database. Apply a decision and its audit record together. Reject competing decisions based on stale state. Record the actor, affected account, change, timestamp and reason. Only admins can read this history. Keep internal notes separate from the rejection reason shown to an applicant. Preserve history after deactivation.
- Use a one-time, operator-only command to appoint the first verified admin. Record the action and permanently disable initial setup after success. If no admin remains usable, a distinct audited recovery command can restore a verified admin or appoint a verified replacement after an offline identity check.
- Use [verified email for password recovery](https://docs.aws.amazon.com/cognito/latest/developerguide/managing-users-passwords.html). A lost authenticator requires an operator identity check. Recovery never changes roles or approvals. A verified email change suspends access for review. A recreated identity must reapply, even if it reuses a username or email.

### Sessions and data

- Protect Workspace, Add plugin, all associated APIs, uploads, reports, replays, logs and direct file links. Verify current account status, role, session ownership and operation on every request, including final plugin activation. Check the backend even if an identity token still verifies after [revocation](https://docs.aws.amazon.com/cognito/latest/developerguide/token-revocation.html). Fail closed on missing or unavailable authorization data.
- Share enabled plugins. Keep chats, uploads, approvals, test runs and evidence private to the current session. Admin status grants account management, without access to another person’s private work. Never put passwords, tokens, one-time codes or authenticator secrets in chat, logs, reports, account records or admin pages.
- Warn before 30 minutes of inactivity or eight hours total. Active runs count as activity only up to that hard limit. Sign-out and expiry invalidate session access immediately, cancel pending approvals, request cancellation of unfinished work and clean up private data. A failed cancellation cannot restore access. Subsequent sign-in starts fresh.
- Suspension and role changes invalidate every affected session, including outstanding links, draft approvals and plugin reviews. A downgraded moderator cannot enable code previously reviewed as an admin.

### Worker isolation and local mode

- Shared mode must block executable plugin trials, activation and test runs when an isolated worker is unavailable. Explain that an isolated worker is required. Metadata inspection must never execute uploaded code. A worker must have access only to the approved inputs and outputs for its job. Deny access to the backend, identity store, credentials and other sessions. [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) supplies the pool and scheduling.
- Keep the original operator chat, fixed-role demo, CLI, machine management and direct machine access private to the operator. Hide machine addresses, paths and credentials from ordinary users. These local tools cannot bypass shared-mode access checks.
- Use the existing backend for the account demo. No new cloud hosting, paid SMS or premium security features. Before any deployment verify student-account permissions, regional availability, remaining shared allowance and expiry. Stop for explicit approval before any possible charge. [Cognito pricing](https://aws.amazon.com/cognito/pricing/) and [delivery quotas](https://docs.aws.amazon.com/cognito/latest/developerguide/quotas.html) do not establish this student account’s eligibility.
- If the account cannot use Cognito within budget, use an explicitly separate offline identity fixture for local checks. Never fall back to it in shared mode. Document unverified cloud behavior.

## Testing decisions

1. Exercise the website and HTTP API with isolated browsers and an offline identity provider. Check verified signup, rate limits, duplicate requests, conflicting decisions, fresh login, rejection, reopening, role changes, direct links, cross-session access and expiry. Check that approvals never start a test. Cover forged roles and identity callbacks, hidden machine data and credentials, cancelled work, permission changes between review and activation, and blocked execution without an isolated worker. Reuse the existing browser session, upload and fake-worker fixtures.
2. Exercise bootstrap and recovery through the operator command and persistent backend. Check a second bootstrap, recovery while an admin is still usable, lost authenticator, changed email, recreated identity, last-admin protection, restart and audit visibility. Verify cancellation and stale session rejection independently of identity-token expiry.

Offline tests cannot confirm Cognito delivery, real authenticator enrollment, AWS quotas or production worker isolation. Keep those checks explicit before enabling the corresponding service.

## Out of scope

Cloud deployment, building the executor pool, downloading or caching models, in-product terminals, shared team history and saved sessions. [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) owns future team features. This design authorizes no live infrastructure changes.
