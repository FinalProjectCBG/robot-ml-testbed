# 89 · Review and activate a test plugin from a ZIP

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

An admin or moderator can upload a test plugin on the website. Users can select its scenario without a source edit.

**Blocked by** [87 · Enforce roles and isolate private sessions](87-role-sessions.md)

**Status** Built locally, under review

- [x] Check the admin or moderator role before upload. Stage a bounded ZIP safely without executing code. Preview source, version, file list, digest and trust warning.
- [x] Require explicit confirmation of the exact contents by the same authorized session. Reject malformed, unsafe, changed or colliding uploads and preserve existing plugins.
- [x] Enable a compatible test plugin with its vulnerability record. Show it in the running website, explain incompatibilities and exercise the individual scenario through approval and a report.
- [x] Preserve installed entries after restart. Keep existing folder installs working. Protect active runs and reject stale selections.
- [x] Keep Add plugin separate from model testing. Show ZIP contents and limits before selection and a clear installed confirmation with the name and type after enabling.
- [x] Block invalid ZIPs in the browser before upload and recheck on the server. Test rejected selections, correction and retry, and direct API requests.
- [x] Show the complete attack manifest, required Python behavior and matching vulnerability example on the upload screen. Demonstrate the example using the ordinary review process.
- [x] After trust approval, test the attack with a matching offline model before publishing its scenario. Reject unusable hooks, queries and commands without affecting the catalog. Verify that a valid package remains usable in a real test.
