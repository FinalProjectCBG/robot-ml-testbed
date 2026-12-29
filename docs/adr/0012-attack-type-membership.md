# Keep attack groups separate from package contents

An attack can belong to several groups. A backdoor can also be an adversarial patch. Selecting both groups should run that scenario once per model, task and environment. A hook describes a different property, such as changing an observation. Names and hooks alone cannot resolve group membership.

Plugin authors may propose groups from the admin-managed catalog. Admins may replace the proposed membership for the reviewed revision. A group rename keeps its identity. Before removing a group, an admin must explicitly move or ungroup its members. Requiring a new upload for each classification change would replace the contents approved in [the plugin review](0009-admin-reviewed-uploads.md).

Keep the original package intact. Bind a proposal to the individual scenarios it resolves, their revisions and the memberships used. A change that affects the proposal requires fresh approval. Reports retain the names and memberships used at the time of the run.
