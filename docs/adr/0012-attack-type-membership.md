# Declare attack groups in the attack manifest

One attack can belong to several groups. A backdoor can also be an adversarial patch. Selecting both groups should run that scenario once per model, task and environment. The hook alone cannot tell the user which technique an attack uses.

The attack author declares the group IDs in `manifest.json`. For example, a trigger delivered through a patch can declare `"attack_type": ["backdoor", "adversarial-patch"]`. An omitted list leaves an attack ungrouped. Validate the declaration before upload and again during [plugin review](0009-admin-reviewed-uploads.md). A package with the field in `vulnerability.json` must move it to the manifest.

The catalog displays the groups declared by the package. Changing membership requires reviewing a revised package. Admins maintain the allowed IDs and display names. Renaming a group keeps its ID. Deletion is blocked while a manifest uses the ID.

Bind a proposal to the individual scenarios, package revisions and groups it resolves. A relevant change requires a fresh preview. Reports keep the names and memberships used at the time of the run.
