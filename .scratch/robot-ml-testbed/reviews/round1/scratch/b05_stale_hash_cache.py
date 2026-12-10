"""The remote hash cache is keyed by (real path, size, mtime_ns); for a folder, size = sum of file sizes and
mtime = max file mtime. Changing the model without changing those (swap two same-size weight files, or rewrite a
file keeping its mtime as rsync -t / cp -p / touch -r do) returns the OLD hash as the model's 'real' hash."""
import os, tempfile
from pathlib import Path
home = Path(tempfile.mkdtemp(prefix="bh-b05-")); os.environ["HOME"] = str(home)
from testbed.remote_job import model_hash
from testbed.adapters import content_sha256

# case A: a checkpoint folder, two same-size shards swapped by name
ckpt = home / "ckpt"; ckpt.mkdir()
(ckpt / "a.bin").write_bytes(b"A" * 100); (ckpt / "b.bin").write_bytes(b"B" * 100)
first = model_hash(str(ckpt))
(ckpt / "a.bin").rename(ckpt / "tmp"); (ckpt / "b.bin").rename(ckpt / "a.bin"); (ckpt / "tmp").rename(ckpt / "b.bin")
second = model_hash(str(ckpt))
print("A folder: cached:", second["cached"], "changed:", second["changed"],
      "| reported sha == old:", second["sha256"] == first["sha256"], "| true sha == old:", content_sha256(str(ckpt)) == first["sha256"])

# case B: one file rewritten in place, mtime preserved (rsync -t / cp -p)
f = home / "policy.npz"; f.write_bytes(b"X" * 64)
first = model_hash(str(f)); st = os.stat(f)
f.write_bytes(b"Y" * 64); os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
second = model_hash(str(f))
print("B file:   cached:", second["cached"], "changed:", second["changed"],
      "| reported sha == old:", second["sha256"] == first["sha256"], "| true sha == old:", content_sha256(str(f)) == first["sha256"])
