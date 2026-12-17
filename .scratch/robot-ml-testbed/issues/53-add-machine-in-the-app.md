# 53: Add, test, edit and remove remote machines from the app

**What to build:** Today a remote machine is added by hand-editing `~/.config/robot-testbed/remote-machines.json`, copying the shape from `config/remote-machines.example.json`, or by passing another file with `scripts/chat_ui.py --machines`. The app can only list machines (`GET /api/machines`, the machines panel) and survey them (`/api/machines/<name>/survey`). Add the flow inside the product: add a machine, test it, edit it and remove it, from the UI or the local API.

**GitHub:** https://github.com/shay7210/robot-ml-testbed/issues/33

**Blocked by:** tickets 40–46 being approved, since they own `machines.py` and the machines panel. This is related to ticket 49 (#1), which covers easy adding of the other plugin kinds, and should use the same API style.

**Status:** open. It needs a short grilling first (see the open questions).

## UI
- [ ] An "Add machine" button on the machines panel opens a form with: name, SSH host (an alias from `~/.ssh/config` or `user@host[:port]`), Python path, scheduler (none / Slurm), and the allowed folders.
- [ ] A "Test connection" button. It runs the same batch-mode ssh the runtime uses, then the existing survey (Python version, GPUs, scheduler, environment), and shows the result before anything is saved. A machine that fails the test can still be saved only after a clear warning.
- [ ] Edit and remove for each machine in the panel. Removing asks for confirmation, and is refused while a run on that machine is in progress.
- [ ] The form explains each field and shows the allowed-folders rule: `/`, the home folder and `~/.ssh` are refused.

## API (on the chat UI's server, 127.0.0.1)
- [ ] `POST /api/machines/test`: test a machine description without saving it.
- [ ] `POST /api/machines`: add a machine.
- [ ] `PUT /api/machines/<name>`: edit a machine.
- [ ] `DELETE /api/machines/<name>`: remove a machine.
- [ ] All of them use the same checks as loading the file (`machines.py`), so a machine added in the UI and one written by hand behave the same.
- [ ] The same protection as the rest of the local API against requests from other sites in the browser (a local token or Origin check), decided together with ticket 49.

## Safety
- [ ] **No passwords or private keys go through the app.** The machine entry names an SSH host and, if needed, the name of a key secret (`identity_secret`) stored with `scripts/manage_secrets.py`. The form shows only whether that secret is set.
- [ ] Host keys are never accepted silently. A first connection to an unknown host shows its fingerprint, and the user accepts it in the UI or adds it to `known_hosts` themselves.
- [ ] The chat agent cannot add, edit or remove machines on its own. At most it can suggest one, which the user saves through the form.
- [ ] Changes are written atomically to the machines file with the right permissions (0600), and a broken entry doesn't stop the others from loading.

## Docs
- [ ] A short "Adding a remote machine" section (in the README from ticket 52) covering the SSH config entry, the key secret, testing it, and Slurm.

## Tests (fake ssh and fake Slurm, as the current suite uses)
- [ ] Adding through the API writes the same entry as the hand-written example, and the machine shows up in the panel and to the agent.
- [ ] Test connection reports success, an unreachable host, a refused key, a missing Python and a missing Slurm, each with a clear message.
- [ ] Refused folders, duplicate names, bad hosts and a removal during a running job each give a clear error.
- [ ] An unknown host key is never accepted without the user.

## Open questions
- Should the app also help write the `~/.ssh/config` entry, or only point to it?
- Should a machine that fails the test be savable at all?
- Are machines per user or shared across a team (ties into multi-team support, #2)?
- Should this be folded into ticket 49 (#1) instead of standing alone?
