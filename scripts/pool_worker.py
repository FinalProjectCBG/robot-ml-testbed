"""Enroll a trusted Linux host and serve approved jobs using an installed isolation image."""
import argparse
import getpass
import importlib.util
import os
import signal
import stat
import sys
import threading
import warnings
from pathlib import Path


def project_path(installed):
    """In installed modes inspect the checkout before importing any project code."""
    script = Path(__file__).absolute()
    root = script.parent.parent
    if installed:
        package = root / "testbed"
        try:
            for path in (root, script.parent, script, package, *package.rglob("*")):
                info = path.lstat()
                if (info.st_uid != os.geteuid() or info.st_mode & 0o022
                        or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))):
                    raise ValueError
        except (OSError, ValueError):
            raise SystemExit("Untrusted worker source. Check checkout ownership and permissions.") from None
        # The verified package is the only checkout code needed by the service.
        # Adding its parent would let unrelated files shadow dependencies.
        if "testbed" not in sys.modules:
            spec = importlib.util.spec_from_file_location("testbed", package / "__init__.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules["testbed"] = module
            spec.loader.exec_module(module)
    elif str(root) not in sys.path:
        sys.path.insert(0, str(root))


class WorkerParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally repeats invalid arguments, which might contain a pasted code.
        super().error("Invalid options. See --help and enter the enrollment code only at the prompt.")


def enrollment_code():
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Enrollment code > ").strip()


def serve(client, cache, box, gpu_mib, *, service=False):
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker
    from testbed.worker_client import WorkerError

    host = Worker(client, ModelCache(cache), box, cpu=len(os.sched_getaffinity(0)),
                  ram_mib=os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20,
                  gpu_mib=gpu_mib)
    if not service:
        client.enroll(enrollment_code())
    stop = threading.Event()
    shutdown = threading.Event()

    def terminate(*_):
        shutdown.set()
        stop.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, terminate)
    try:
        host.serve(stop)
    except WorkerError:
        if not client.rejected:
            raise
    if client.rejected:
        print("Worker access denied. Check for a revoked identity in Machine pool.", file=sys.stderr)
        return 77
    if not host.ready.is_set() or host.fault.is_set():
        print("Isolation unavailable. Check the worker and confirm cleanup.", file=sys.stderr)
        return 1
    return int(service and not shutdown.is_set())


def service_main():
    from testbed import worker_service
    from testbed.pool_isolation import LinuxSandbox
    from testbed.worker_client import WorkerClient, WorkerError

    try:
        with worker_service.installed() as (config, instance, cache):
            client = WorkerClient(config["origin"], config["token"])
            box = LinuxSandbox(config["image"], instance=instance)
            return serve(client, cache, box, config["gpu_mib"], service=True)
    except (OSError, ValueError, WorkerError, KeyError, TypeError):
        print("Cannot start worker. Check service identity, isolation and lab connectivity.", file=sys.stderr)
        return 1


def main():
    if sys.argv[1:] == ["--service"]:
        project_path(installed=True)
        return service_main()
    parser = WorkerParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--origin", required=True, help="Lab HTTPS origin")
    parser.add_argument("--image", required=True, help="Approved local image ID (sha256:...)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cache", type=Path, help="Run once with a dedicated private model cache directory")
    mode.add_argument("--install", action="store_true", help="Install and start the Linux systemd service")
    parser.add_argument("--gpu-mib", type=int, nargs="+", default=[],
                        help="Usable MiB per GPU in device index order. Omit for CPU only.")
    args = parser.parse_args()
    project_path(installed=args.install)
    from testbed import worker_service
    from testbed.pool_isolation import LinuxSandbox
    from testbed.worker_client import WorkerClient, WorkerError

    try:
        worker_service.validate_settings(args.origin, args.image, args.gpu_mib)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    if sys.platform != "linux" or not sys.stdin.isatty():
        parser.exit(2, "Enrollment requires Linux and a private terminal.\n")
    try:
        client = WorkerClient(args.origin)
        if args.install:
            worker_service.install(client, args, Path(__file__), enrollment_code)
            print("Worker service enabled. Verify the checks in Machine pool.")
            return
        return serve(client, args.cache, LinuxSandbox(args.image), args.gpu_mib)
    except worker_service.ServiceError as error:
        parser.exit(2, f"{error}\n")
    except (EOFError, OSError, ValueError, WorkerError, getpass.GetPassWarning):
        parser.exit(2, "Cannot start the worker. Check the approved host, cache, enrollment and lab connection.\n")


if __name__ == "__main__":
    sys.exit(main())
