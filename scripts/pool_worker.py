"""Enroll a trusted Linux host and serve approved jobs using an installed isolation image."""
import argparse
import getpass
import os
import re
import signal
import sys
import threading
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.model_cache import ModelCache  # noqa: E402
from testbed.pool_isolation import LinuxSandbox  # noqa: E402
from testbed.pool_worker import Worker  # noqa: E402
from testbed.worker_client import WorkerClient, WorkerError  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True, help="Lab HTTPS origin")
    parser.add_argument("--image", required=True, help="Approved local image ID (sha256:...)")
    parser.add_argument("--cache", required=True, type=Path, help="Dedicated private model cache directory")
    parser.add_argument("--gpu-mib", type=int, nargs="+", default=[],
                        help="Usable MiB per GPU in device index order. Omit for CPU only.")
    args = parser.parse_args()
    if not args.origin.startswith("https://") or not re.fullmatch("sha256:[0-9a-f]{64}", args.image):
        parser.error("Supply a lab HTTPS origin and approved local image ID.")
    if len(args.gpu_mib) > 128 or any(not 0 < n < 2**31 for n in args.gpu_mib):
        parser.error("Supply usable memory for each GPU.")
    if sys.platform != "linux" or not sys.stdin.isatty():
        parser.error("Enrollment requires Linux and a private terminal.")
    try:
        client = WorkerClient(args.origin)
        cache = ModelCache(args.cache)
        host = Worker(client, cache, LinuxSandbox(args.image), cpu=len(os.sched_getaffinity(0)),
                      ram_mib=os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20,
                      gpu_mib=args.gpu_mib)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            client.enroll(getpass.getpass("Enrollment code > ").strip())
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        host.serve(stop)
        if not host.ready.is_set() or host.fault.is_set():
            parser.error("Isolation unavailable. Check the worker and confirm cleanup before enrolling again.")
    except (EOFError, OSError, ValueError, WorkerError, getpass.GetPassWarning):
        parser.error("Cannot start the worker. Check the approved host, cache, enrollment and lab connection.")


if __name__ == "__main__":
    main()
