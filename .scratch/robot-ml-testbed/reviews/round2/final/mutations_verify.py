"""Every MISSED or HANG result so far, re-run against the whole suite (minus the docker test and the known-flaky time-limit test)."""
import runpy, json, glob
base = runpy.run_path("/private/tmp/claude-501/-Users-shshalom-Library-Application-Support-Claude-scratch-workspaces-186acc51-baf9-4150-a5c6-2b1607ba2965-ae6cdefa-a29d-44f9-af49-72d85aede8c8-scratch-2026-11-24-abe7ac/61f5b1fe-c5b0-4af1-a6bc-48a0e6ad7888/scratchpad/impl_work/remote-machines/round2/final/mutations_final.py")
W = "/private/tmp/claude-501/-Users-shshalom-Library-Application-Support-Claude-scratch-workspaces-186acc51-baf9-4150-a5c6-2b1607ba2965-ae6cdefa-a29d-44f9-af49-72d85aede8c8-scratch-2026-11-24-abe7ac/61f5b1fe-c5b0-4af1-a6bc-48a0e6ad7888/scratchpad/impl_work/remote-machines/round2/"
last = {}
for f in glob.glob(W + "results[0-3].jsonl") + glob.glob(W + "tools/x/res*.jsonl") + [W + "results_final.jsonl"]:
    for l in open(f):
        r = json.loads(l); last[r["id"]] = r["status"]
# resume results override first-pass ones (they deselect the flaky test)
for f in glob.glob(W + "tools/x/res*.jsonl"):
    for l in open(f):
        r = json.loads(l); last[r["id"]] = r["status"]
todo = {i for i, s in last.items() if s != "CAUGHT"}
MUTATIONS = [dict(m, tests=[""], timeout=1500) for m in base["MUTATIONS"] if m["id"] in todo]
