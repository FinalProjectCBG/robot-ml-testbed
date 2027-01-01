# Account approval walkthrough

**Use the offline demo for the walkthrough.** It runs on loopback with fictional identities. Anyone who can reach it can pick any profile, including the first Admin. Keep it on a private computer. No AWS login, real email, authenticator, chat provider or simulator installation is needed.

## Appoint the first Admin

From the repository root, use the [quick-start Python environment](../README.md#get-your-first-report) with `requirements.txt` installed. Keep this terminal open so you can reuse the same directory.

```sh
umask 077
demo=$(mktemp -d)
python scripts/account_ui.py --offline-demo --state-dir "$demo" --port 0
```

Open the printed loopback URL. Check for **Offline demo**. Choose **Sign in or request access**, select **alex** and click **Continue**. This first visit records the simulated verified identity. Leave the request blank and sign out. Press Ctrl+C in the terminal, then run both commands in that shell.

```sh
python scripts/account_admin.py bootstrap --offline-demo --state-dir "$demo" \
  --issuer urn:testbed:offline --subject alex --reason "Appoint the lab lead"
python scripts/account_ui.py --offline-demo --state-dir "$demo" --port 0
```

Open the **new** URL in two independent browser profiles, such as a regular window for Alex and a private window for Maya. Tabs in the same profile share cookies. Sign in as Alex again. **Manage accounts** should now appear. Bootstrap works only once per installation.

## Review a request and withdraw access

1. **Maya** selects **maya**, enters “Compare control policies” under **Reason for access** and clicks **Submit request**. Check for **Request pending**. A pending account cannot open Workspace, even by direct link.
2. **Alex** opens **Manage accounts**, refreshes if necessary and selects **maya**. Check the verified email, request time and reason. To try rejection, enter a private note and a separate applicant explanation, then click **Reject**. Maya can **Check status** to see the explanation. Alex can enter a new note and **Reopen request**.
3. **Alex** enters a private note and clicks **Approve as User**. **Maya** checks status again or reloads after a rejection. To enter Workspace, sign out and choose **maya** again. Account approval never starts a test.
4. **Maya** clicks **Open Workspace**, uploads [bc_policy.npz](../models/bc_policy.npz) under **Upload model**, selects `mujoco` and `sensor-offset`, keeps the default environment and task, then clicks **Review test**. Check the settings and the disabled **Approve and run** button. Click **Cancel proposal**.
5. **Alex** selects **Moderator** under **New role**, enters a note and clicks **Change role**. The old session closes. **Maya** signs back in and opens **Workspace → Add plugin → Attack manifest**. Download `angle-offset.zip`, close the guide and select **Upload attack ZIP**. Inspect the files. The site blocks trials and activation of executable code.
6. **Alex** changes Maya back to **User** with a reason. The open review clears within a few seconds. Maya must sign in again and loses **Add plugin**. Try **Suspend access** and **Reinstate access** with separate notes. Each ends Maya’s sessions. Only Alex can see the private notes.
7. Sign out, stop the server with Ctrl+C and repeat only the `account_ui.py` command with the same `"$demo"`. At the new URL, sign in as Alex and select **Manage accounts → maya**. Check **Decision history** for the decisions, actor, time and reasons. A new directory starts an independent demo.

Both account modes require an [isolated worker](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) for test runs, executable trials and activation. Neither CLI mode supplies one. Admins can manage the [machine pool](machine-pool.md), accounts, attack type names, environment data and task definitions. Keep operator chat, fixed-role `chat_ui.py --plugin-role` servers, machine connections and CLI tools private. Never proxy these tools into the account site.

For a second Workspace example, [review a model link or named model](model-links.md) using recorded public metadata. To exercise the queue and replay with a test-only worker, run the separate [offline pool walkthrough](pool-walkthrough.md).

## Private conversation history

Use the same private `--state-dir` across restarts. The server creates `demo-history.sqlite3` for the offline demo or `history.sqlite3` for hosted accounts, separately from access decisions. History starts with new work saved on this version. Existing operator folders stay untouched. The site never imports them.

1. Open **Workspace**. A new conversation stays off the list until you send a message, select or upload a model, or save a setup with **Review test**. Use **Search conversations** to find a title or **Rename** to keep your own title.
2. Open **New chat** to work on a second test. The sidebar shows progress in other conversations. Closing the tab leaves the session active. Only the browser session that approved a run can cancel it. If another tab changes the setup, refresh before editing or approving.
3. Sign back in with the same account and choose a conversation. **Run history** opens on the latest run. Select an earlier one to inspect **Approval details**, download a **Report** or **Step log**, or play a supported **Replay**. The saved setup stays editable. **Review rerun** checks the original inputs and worker requirements. Replace changed or unavailable inputs, review any exclusions and approve a fresh proposal to run again.
4. To remove a conversation, finish or cancel active work and wait for cleanup. Choose **Delete** and confirm **Delete conversation**. This removes its messages, approvals, results and replay data, and revokes the links. An upload stays until the last conversation using it is deleted. The separate access audit remains intact.

Only the approved owner can open or delete a conversation. The site identifies that account by verified issuer and subject. Reusing an email address cannot transfer history. Suspension blocks access until reinstatement. Admins see installation usage and can manage access, plugins and workers without permission to read someone else’s work.

The defaults are **2 GiB per account** and **20 GiB per installation**. Set positive byte counts with `--account-limit-bytes` and `--installation-limit-bytes` on `scripts/account_ui.py`. History storage includes saved data and 17 MiB reserved per runnable combination at approval. The sidebar warns at 80% of either limit. If space runs out, existing history remains readable. Delete unneeded conversations to free space or ask the operator for help. The server never evicts history automatically.

### Optional Workspace chat

The account website starts without a chat provider. To use one OpenAI-compatible endpoint that supports tool calls, pass `--llm-config /private/workspace.json` to `scripts/account_ui.py`. The operator chooses the model and destination. There is no fallback provider. For example, a local fixture listening on port 9000 could use this file.

```json
{"backend":"openai-compatible","model":"offline","options":{"base_url":"http://127.0.0.1:9000/v1"}}
```

The offline demo accepts only loopback endpoints without a key. For hosted use, remote endpoints require HTTPS. If a key is required, set `api_key_secret` to the name managed with `scripts/manage_secrets.py`. Only use an authorized provider within the installation’s budget. Keep credentials out of prompts and configuration files.

Choose a run under **Run history** and ask “Which scenarios failed?” The provider receives the question, up to 12 previous messages, the current setup, catalog choices and a summary of the selected run. Private model names come from this conversation only. The summary covers the first eight jobs with their model, task, environment and status. Completed jobs include the baseline and up to eight scenario outcomes each. Larger summaries are marked incomplete. Check the full report for omitted outcomes.

Workspace excludes other conversations, raw logs, model files, replay data and configured secrets from chat requests. Chat can prepare a review. Starting a test still requires a separate approval and an eligible worker. If chat fails, use **Advanced setup** to continue with the same choices. Saved results remain available.

## Check the walkthrough offline

Use an environment with `requirements-dev.txt`, Python Playwright and Google Chrome installed. Run from the repository root.

```sh
ROBOT_TESTBED_ENV_FILE=/dev/null DOCKER_HOST=unix:///nonexistent/docker.sock \
  python -m pytest -q -rs tests/test_account_*.py tests/test_conversation_*.py tests/test_plugin_sessions.py
```

Check for skipped browser tests. The [Chrome walkthrough](../tests/test_account_decisions.py) starts the CLI twice and checks the durable history. [Workspace tests](../tests/test_account_workspace.py) check isolation, role restrictions and private operator routes. [Session tests](../tests/test_account_sessions.py) use a non-executing test worker to check that cancellation is requested and old links fail even if the worker ignores it. [Hosted login tests](../tests/test_account_cognito.py) use a loopback provider, including an outage. Failed verification or an unavailable provider must leave the visitor without a session or demo option.

## AWS readiness and cost limits

**Live sign-in is pending.** The personal AWS Free Tier account has a **$0 out-of-pocket budget**. After the owner created a pool in CloudShell, the latest read-only Cognito `ListUserPools` check found **one pool in `us-east-1`**. The restricted profile could list the pool but lacked permission to inspect its settings or MFA configuration. The creation script requested Lite, username sign-in with a verified email alias, email recovery and required authenticator codes. Verify these settings before relying on them.

The pool creation step did not create a hosted domain or app client. Confirm the client, hosted domain, lab HTTPS origin and callback before testing real sign-up. The offline walkthrough uses fictional accounts.

Before any separately authorized live work, recheck the temporary login with `aws sts get-caller-identity --profile robot-student` privately. Keep account identifiers out of reports. An authorized operator with access to the specific pool must verify its settings, regional availability, plan and quotas. The application needs no AWS CLI profile, IAM keys or permission to enumerate pools.

- Have the account owner confirm remaining allowance, shared usage, Free Tier or credit expiry, and the cost after expiry. Stop if anything is unknown. Obtain explicit approval before any potential charge or plan upgrade. Do not create resources or widen permissions for this walkthrough.
- [Cognito pricing](https://aws.amazon.com/cognito/pricing/) lists 10,000 monthly active users for direct sign-in on Lite and Essentials, shared at account or organization level outside GovCloud. [Default email delivery](https://docs.aws.amazon.com/cognito/latest/developerguide/quotas.html) is limited to 50 messages per account per day. Count verification, resends and recovery. Neither figure confirms remaining capacity. Avoid paid delivery, SMS, premium protection and new hosting.
- Real registration, email delivery and recovery, authenticator enrollment, hosted redirects, logout, TLS and production isolation remain unverified. Check them separately before enabling the corresponding service.

## Hosted configuration reference

Use only with an authorized existing [Cognito user pool](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools.html) and a trusted lab HTTPS proxy. All values below are examples. Store this JSON outside the checkout.

```json
{
  "origin": "https://lab.example.test",
  "domain_prefix": "testbed",
  "pool_id": "us-east-1_Example",
  "client_id": "exampleclient",
  "totp_required": true
}
```

1. Confirm username and password registration, verified email, [email recovery](https://docs.aws.amazon.com/cognito/latest/developerguide/managing-users-passwords.html) and mandatory [authenticator app codes](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-mfa-totp.html) for everyone. Disable remembered-device bypass and alternative identity providers. `totp_required` records the operator’s confirmation. It cannot configure the pool or prove enrollment.
2. Use a public client without a client secret, the [authorization code flow](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html) with S256 PKCE and scopes `openid email`. Register the exact callback `https://lab.example.test/auth/callback` and sign-out URL `https://lab.example.test/`. Leave the trailing slash off `origin`. Set `domain_prefix` to the prefix alone. Allow outbound HTTPS to the pool’s hosted domain for token exchange and its regional issuer for [signing keys](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-verifying-a-jwt.html).
3. The server command is `python scripts/account_ui.py --cognito /private/pool.json --state-dir /private/lab --port 8765`. Use a dedicated operator-only directory and one listener. Proxy the configured HTTPS origin to `127.0.0.1:8765`, preserving Host and Origin. Open the HTTPS URL. Exclude callback queries, cookies, headers and bodies from logs. Never store passwords, codes, tokens or authenticator secrets in notes, chat or reports.
4. Login attempts are browser-bound, single-use and expire after five minutes. Keep clocks synchronized. [Lite’s classic UI](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-sign-in-feature-plans.html) can ignore `prompt=login`. The backend checks signed authentication time. If a stale login fails, use **Sign out of Cognito and try again**. **Sign out** revokes the local session before redirecting to [Cognito logout](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html). Provider outages never select the offline demo.

## Operator access and recovery

Keep the hosted `accounts.sqlite3`, catalog and private session directory protected and separate from the demo’s `demo.sqlite3`. Only the operator runs `scripts/account_admin.py`. For hosted accounts omit `--offline-demo` and use the lab state directory. After the first verified sign-in, obtain the verified [issuer and subject](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-the-id-token.html) through an authorized identity check. Use the stable subject, never a username or email.

Use local storage with directory locks and no symbolic links. Keep the history databases outside publicly served directories. Closing the website clears temporary session copies. After a crash, restarting in the same mode reclaims abandoned copies from marked listener directories under `sessions/`. Saved uploads remain in the owner’s history. Other live listeners keep their own files. Older builds left unmarked folders there. Stop all older listeners before inspecting those folders and remove only confirmed temporary uploads.

```sh
python scripts/account_admin.py bootstrap --state-dir /private/lab \
  --issuer "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Example" \
  --subject "$verified_subject" --reason "Appoint the verified lab lead"
```

For subsequent actions replace `bootstrap` with the command below, use the affected identity and an appropriate audit reason, and add `--verified-offline` **only after checking identity offline**. These commands change local records only.

| Situation | Operator action |
| --- | --- |
| Lost authenticator | Run `lock-authenticator` to revoke access. Have an authorized provider operator handle the reset and verify enrollment separately. Then run `restore-authenticator`. Approval and role stay unchanged. |
| No usable Admin remains | Use `recover` for a verified Admin or verified replacement. It grants Admin and unlocks that account. It fails before bootstrap or while an Admin remains usable. |
| Verified email changes | The next verified login suspends an approved account for Admin review. A recreated identity with a new subject must apply again. |

Session warnings begin in the last five minutes. Inactivity ends a visit after 30 minutes. Active work can extend it only to eight hours. Sign-out, expiry, access changes and server restart end the session and cancel unfinished work. Completed results survive. Interrupted combinations stay unscored. Use the site to suspend an account promptly. [Provider token revocation](https://docs.aws.amazon.com/cognito/latest/developerguide/token-revocation.html) alone cannot invalidate an existing local session.
