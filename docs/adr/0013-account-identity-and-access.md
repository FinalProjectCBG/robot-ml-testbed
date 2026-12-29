# Separate account identity from permission to use the testbed

Amazon Cognito handles passwords for the shared installation if the student account supports it within the zero-cost budget. The existing backend keeps access decisions, roles and the audit history. A verified login identifies a person. It does not grant access to the testbed.

A one-time operator command appoints the first admin by verified issuer and subject and records the appointment. Signing up first cannot confer privileges. Use the stable identity to keep private work separate, even when an email address changes. Enabled plugins are shared. Team membership and shared history remain in [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2).

The shared installation stores access decisions in a local SQLite database. An admin can revoke every active session immediately without waiting for an identity token to expire. Changing a role requires a fresh sign-in. Recovery restores the ability to sign in and leaves the approval decision unchanged.

Hosted login uses a verified recovery email and an authenticator app for everyone. The shared website protects Workspace, Add plugin and every associated operation and file. The original single-operator chat, fixed-role demo, CLI and direct machine access stay private to the operator.

A pending visitor must sign in again after approval. Keep account decisions and authentication material outside the reach of every plugin. The existing [local plugin trust decision](0009-admin-reviewed-uploads.md) assumes an operator-controlled host. In shared mode, block executable plugin activation and test runs unless a separate worker can enforce isolation.
