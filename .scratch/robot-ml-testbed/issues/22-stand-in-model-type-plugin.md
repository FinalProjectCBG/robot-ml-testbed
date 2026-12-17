# 22: Stand-in model-type plugin

**What to build:** A second, small model-type plugin with known behavior is added as a folder, with no change to the core, proving the plugin system. A plugin with no vulnerabilities is also accepted.

**Blocked by:** 17 (Tracer bullet)

**Status:** resolved

- [x] Adding the stand-in plugin folder needs no change outside it
- [x] A request for the stand-in model type runs and reports, with expected outcomes for a model that obeys limits and one that violates them on a trigger
- [x] A plugin with no vulnerabilities loads, and a request for it reports zero scenarios with a clear note

## Comments

- `model_types/stand-in/`: manifest plus its own `models.py` (stand-in-steady, stand-in-runaway) and two vulnerabilities, trigger-runaway (model, against the steady reference) and sensor-noise (observation). Steady passes both; runaway fails only trigger-runaway. A test copies the folder alone to another place and runs it.
- Plugin code: `loading.module` names a Python file inside the plugin folder; it is imported when the plugin loads and every class in its `MODELS` dict is registered. The same source is imported once; an edited file replaces the models it registered; errors name the plugin. Plugin code is trusted like the rest of the repository (kept in git, reviewed).
- `loading` must be an object with an `adapters` list, and a request's model and reference must use one of those adapters (`stand-in` means a registered model name).
- A type with no vulnerabilities runs the baseline only; the report's `notes` says so, and the render shows it.
- The bibliography check now covers every model type's in-review sources.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/21
