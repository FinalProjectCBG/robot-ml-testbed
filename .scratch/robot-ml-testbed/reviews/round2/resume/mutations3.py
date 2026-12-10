"""Round 2 (examiner 2): the earlier list plus extra new mutations (X-*)."""
import runpy
from pathlib import Path
base = runpy.run_path(str(Path(__file__).resolve().parents[1] / "mutations2.py"))
M = base["M"]; FR = base["FR"]; RUNS = base["RUNS"]; SECR = base["SECR"]; UI = base["UI"]; MACH = base["MACH"]; READ = base["READ"]; AG = base["AG"]; CMD = base["CMD"]
EXTRA = [
 M("X-F1","frames.py","MAX_SIDE = 64","MAX_SIDE = 4096",FR,"frames not shrunk"),
 M("X-F2","frames.py","    if image.shape[2] >= 3:\n        image = image[..., :3]","    if image.shape[2] >= 3:\n        image = image[..., :]",FR,"alpha/extra channels kept"),
 M("X-F3","frames.py","value.ndim == 3 and value.dtype == np.uint8","value.ndim == 3",FR,"non-8-bit arrays taken as camera images"),
 M("X-S1","secrets.py","repr(value)[1:-1], json.dumps(value)[1:-1], ","",SECR+["test_remote_security.py"],"repr/JSON-escaped forms of a value not blanked"),
 M("X-S2","secrets.py","        self.pairs = sorted(forms, key=lambda p: -len(p[0]))","        self.pairs = sorted(forms, key=lambda p: len(p[0]))",SECR+["test_remote_security.py"],"shorter value replaced before one containing it"),
 M("X-S3","secrets.py","            return {self(key): self(item) for key, item in value.items()}","            return {key: self(item) for key, item in value.items()}",SECR+["test_remote_security.py","test_remote_machines.py"],"dict keys not blanked"),
 M("X-J1","remote_job.py","MAX_POLL_BYTES = 1 << 20","MAX_POLL_BYTES = 1 << 40",RUNS,"poll returns unbounded step-log bytes"),
 M("X-J2","remote_job.py",'        if relative in KEPT or relative.endswith(("/trace.jsonl", "/result.json")) or relative.endswith(".tmp"):','        if relative in KEPT:',RUNS,"collect lists step logs/results/tmp as kept files"),
 M("X-J3","remote_job.py",'    if reason and reason not in ("None", "(null)"):','    if reason:',RUNS,"Slurm '(null)' reason shown as a wait reason"),
 M("X-J4","remote_job.py","def _tail(path, size=2000):","def _tail(path, size=20):",RUNS,"error tail cut to 20 bytes"),
 M("X-J5","remote_job.py","    answer[\"stages\"] = [json.loads(line) for line in lines[stages_from:] if line.strip()]","    answer[\"stages\"] = [json.loads(line) for line in lines if line.strip()]",RUNS,"poll resends every stage each time"),
]
MUTATIONS = base["MUTATIONS"] + EXTRA
