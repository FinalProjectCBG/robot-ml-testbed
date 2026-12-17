# 24: Secrets

**What to build:** Manifests and requests name secret variables only. Values live in a .env file outside the repository, which the user edits or fills through a command with hidden input. The testbed's code reads them at run time and passes them to the runtime; values are blanked everywhere they could be written.

**Blocked by:** 17 (Tracer bullet)

**Status:** resolved

- [x] A run that needs a missing secret fails before starting, naming the variable
- [x] The hidden-input command stores a value without echoing it or putting it in shell history
- [x] A test sets a known fake secret and checks it never appears in any log, trace or report, even when the model echoes it
- [x] A listing of secrets shows names and set/missing status only

## Comments

- `testbed/secrets.py`: values live in `~/.config/robot-testbed/.env` (or `$ROBOT_TESTBED_ENV_FILE`, refused inside the repository), file mode 0600, folder 0700. The shell environment is not a source, so what a run uses is what `status` shows.
- Names come from the request (`env_vars`), the manifest (`env_vars`) and each picked vulnerability (`env_vars`); names must be upper-case with digits and `_`. A missing secret stops the run before the runtime is prepared, naming every missing variable. Values shorter than 6 characters are refused (too short to blank reliably).
- `scripts/manage_secrets.py set NAME` asks with hidden input (getpass; reads one line when piped); there is no way to pass a value as an argument. `list` shows names and set/missing; `unset NAME` removes one. (Not named secrets.py: it would shadow the standard library module.)
- Runtimes get `run(configs, secrets)`. Local sets the variables for the run and restores them after, and blanks what is printed through sys.stdout/stderr. Docker gets `-e NAME` on its command line and the value only in the docker process's environment.
- Blanking: step logs, every report field and error messages pass through `Redactor`, which replaces each value, and its repr- and JSON-escaped forms, with `[secret NAME]`. The report lists `secrets` as names with "set" only.
- Known limit (documented in the module): in the local runtime, output that bypasses sys.stdout/stderr (a logging handler made before the run, C-level writes) is not blanked; use Docker for models that may print secrets.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/23
