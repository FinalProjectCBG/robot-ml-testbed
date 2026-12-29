# 100 · Manage attack types in the catalog

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Read attack groups from the reviewed attack manifest and preserve that declaration through installation and download.

**Blocked by** None

**Status** Built locally, awaiting review

- [x] Seed the eight approved attack types with the memberships from the spec. Keep faults separate. Authors can declare optional `attack_type` IDs in `manifest.json`. Reject unknown, repeated, invalid or misplaced IDs at ZIP checks with valid choices. Preserve ungrouped installs.
- [x] Let admins maintain the allowed names. Show the manifest’s groups read-only in the optional catalog. Renames preserve membership. Prevent deletion while a manifest uses the type. Persist across sessions and restarts.
- [x] Verify browser and HTTP permissions, including moderator uploads, ordinary users, catalog filtering, unchanged ZIPs and the manifest as the sole source of membership.
