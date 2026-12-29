# 100 · Manage attack types in the catalog

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Group scenarios by attack technique without modifying installed code or package contents.

**Blocked by** None

**Status** ready-for-agent

- [ ] Seed the eight approved attack types with the memberships from the spec. Keep faults separate. Authors can declare optional attack_type IDs in vulnerability.json. Reject unknown, repeated or invalid IDs at ZIP checks with valid choices. Preserve ungrouped installs.
- [ ] Let admins maintain types and replace membership for an exact scenario revision in the optional catalog. Renames preserve membership. Prevent deletion until members are reassigned or explicitly ungrouped. Persist across sessions and restarts.
- [ ] Verify browser and HTTP permissions, including moderator uploads, ordinary users, catalog filtering, unchanged ZIPs and the assignment rules.
