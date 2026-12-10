# 44: Run on a remote machine through its scheduler and output folder

**What to build:** Run a request whose model lives on a remote machine, where it is read in place rather than copied. When there's a scheduler, the run goes through Slurm; otherwise it starts directly over SSH. Each run writes to its own folder inside the output folder. The live view polls that folder. The report and step logs are copied back, and large files stay on the remote machine. The model is hashed inside the first job.

**Spec:** `spec-remote-machines.md`. User stories: 45, 63–79, 86–88.

**Blocked by:** 40 (Model process), 41 (Environment process), 42 (Remote machines)

**Status:** open

- [ ] The model record holds a remote location (machine and path) and an output folder.
- [ ] Each run writes to `<output folder>/<run-id>/`: the job's input without secrets, the step logs, stderr, the report and large files.
- [ ] Secrets reach the job only through its environment.
- [ ] Scheduler (Slurm):
  - [ ] the job is submitted with the recipe's resources and the job wall time;
  - [ ] status is checked;
  - [ ] **Cancel run** asks for confirmation, then cancels the job;
  - [ ] a lost or killed job gives an error outcome with the reason.
- [ ] A request on a machine with a scheduler is invalid without a job wall time.
- [ ] The scheduler belongs to the remote machine and is not a runtime; the runtime stays SSH.
- [ ] Progress shows these stages: uploading, queued (the job number, and the wait if Slurm gives it), starting, scenario n of N, copying back.
- [ ] The live view polls the step logs every few seconds, never over an SSH connection held open.
- [ ] Copying back:
  - [ ] the report and step logs are copied back;
  - [ ] large files are listed with their remote path and size, and a **Copy path** button;
  - [ ] the **Fetch** button goes through a command approval (43).
- [ ] Remote hashing:
  - [ ] the first job hashes the model, and the hash is cached, keyed by path, size and modification time;
  - [ ] until then the proposal shows a fingerprint;
  - [ ] the report records the real hash;
  - [ ] a changed model is flagged as not verified.
- [ ] The same request gives the same report locally and remotely.
- [ ] Tests at the request seam with fake `ssh`, `sbatch`, `squeue` and `scancel` that keep job state in files.
- [ ] An optional real-machine test runs only when an environment variable names a registered remote machine.
