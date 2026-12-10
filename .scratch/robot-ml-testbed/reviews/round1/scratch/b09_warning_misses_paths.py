"""The card's ⚠ line (paths_outside) misses absolute paths glued to an option, after ':' or ',', or inside quoted
code, so a command that writes or reads outside the user's folders shows no warning."""
from testbed.commands import paths_outside
folders = ["/data/models"]
for cmd in ["tar -xzf x.tgz -C/home/me/.ssh",
            "cp model.pt -t/etc",
            "rsync -a /data/models/x host:/home/other/",
            "python -c \"import shutil; shutil.rmtree('/scratch/shared')\"",
            "cat /data/models/a,/etc/shadow",
            "PATH=/tmp/evil:$PATH python x.py",
            "ls /data/models-other"]:
    print(f"{cmd!r:70} -> outside={paths_outside(cmd, folders)}")
