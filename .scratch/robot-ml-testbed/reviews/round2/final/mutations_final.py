"""Round 2 final examiner: the planned list (tools/x/mutations3.py) plus a few more (Y-*)."""
import runpy
base = runpy.run_path("/private/tmp/claude-501/-Users-shshalom-Library-Application-Support-Claude-scratch-workspaces-186acc51-baf9-4150-a5c6-2b1607ba2965-ae6cdefa-a29d-44f9-af49-72d85aede8c8-scratch-2026-11-24-abe7ac/61f5b1fe-c5b0-4af1-a6bc-48a0e6ad7888/scratchpad/impl_work/remote-machines/round2/tools/x/mutations3.py")
M = base["M"]; MACH = base["MACH"]; CMD = base["CMD"]; READ = base["READ"]
EXTRA2 = [
 M("Y-W1","machines.py","signal.signal(signal.SIGHUP, stop)\n","",MACH,"remote watchdog ignores ssh hang-up (command keeps running when ssh is cut)"),
 M("Y-C1","commands.py","return _or_failed(proposal, lambda: _fetch(proposal, machine, run_folder))","return _fetch(proposal, machine, run_folder)",CMD+["test_remote_runs_ui.py"],"a Fetch that cannot start escapes, stays 'running'"),
 M("Y-RR1","remote_read.py","    if not inside(path, folders):  # checked","    if False:  # checked",["test_remote_security.py","test_remote_machines.py","test_proposal_safety.py"],"no allowed-folder check on the remote side at all (sanity)"),
]
MUTATIONS = base["MUTATIONS"] + EXTRA2
