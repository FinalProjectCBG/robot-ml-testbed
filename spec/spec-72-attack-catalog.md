# A package for each scenario and an optional admin catalog

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Plugin uploads](spec-72-plugin-uploads.md) · Approved for local implementation

## Problem statement

The MuJoCo demonstration runs six scenarios. Five come from model definitions and one comes from a ZIP. An admin who wants to examine or reuse them has to hunt through different parts of the repository.

## Solution

Give every existing scenario a package. Let an admin inspect and download these packages from an optional read-only Attack catalog on Add plugin.

## User stories

1. As an admin I can open the catalog when needed and otherwise continue adding a plugin as usual.
2. As an admin I can find a scenario by name or description and combine filters for model type, attack or fault, hook, origin and test level.
3. As an admin I can inspect what a scenario does, its source, failure rule, settings and requirements before downloading its ZIP.
4. As an admin I can see the difference between an existing built-in scenario, a newly enabled upload and a package that needs a particular test setup.
5. As a tester I get the same scenario names, settings, comparisons, outcomes and evidence as before.
6. As a moderator I keep my existing installer permissions. Only admins can query the catalog and download its packages.

## Implementation decisions

- Use the existing vulnerability database as the source of truth. Identify a scenario by model type and name. Preserve order, paired planner controls, reference checks, capabilities, provenance, levels and parameters. Avoid a second hand-maintained registry.
- Cover the 24 bundled scenarios across four model types. Include enabled uploads as they become available. Keep angle-offset and brightness-flicker working as installable examples. An example becomes an active entry on enable.
- Use the #72 ZIP layout with manifest.json, vulnerability.json and an actual Python implementation for each hook. Preserve installed upload contents. Expose the four reference-only comparisons as data-only packages with a clear requirement for a reference model. Explain any setup the offline installer cannot exercise, including hardware-only scenarios. Keep duplicate, role, review and trial protections intact.
- Catalog reads and downloads must not run plugin code or accept arbitrary file paths. Treat package text as data. A bad entry must not expose files outside the package. Keep ordinary selection and installer examples available as before.
- The six MuJoCo cases are sensor-offset, worst-of-k, sensor-noise, stuck-joint, action-delay and the enabled angle-offset. Preserve all six, including the simulated faults.

## Testing decisions

Check exported packages against the original records, exercise ordinary package validation and trial where supported and compare requests through reports and step logs with the six-case example. Check the browser and HTTP endpoints for the three roles, combined queries, details, downloads and visibility after enablement. Use only local fixtures.

## Out of scope

Changes to the separate #63 branch, AWS identity, live hardware, arbitrary SQL, remote machines, model downloads and changes to chat intake in #74.
