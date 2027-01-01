"""Trusted review of executable additions on the shared account website."""
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import plugin_uploads
from .plugin_folders import files_sha256, folder_files
from .plugin_ui import RequestError, shared_catalog_root
from .pool_jobs import JobSpec, Needs, TRIAL_UNAVAILABLE, public_wait


TRIAL = Needs(1, 1024)


def selected_packages(root, request):
    """Resolve approved worker inputs using only the shared site's metadata."""
    from .attack_catalog import shared_attacks
    from .plugin_presets import workspace_environments

    if root is None or root.is_symlink():
        raise ValueError("Missing shared catalog")
    scope = shared_catalog_root.set(root)
    try:
        packages = list(shared_attacks(request["model_type"], request["scenarios"]))
        catalog = workspace_environments()
        name = request["environment"]
        if name not in catalog:
            raise ValueError("Simulator unavailable")
        if name in catalog.added:
            folder, hashes = catalog.added[name]
            if folder.parent == root / "simulators":
                revision = files_sha256(hashes)
                files = {path: (folder / path).read_bytes().decode("utf-8") for path in hashes}
                if folder.name != "upload-" + revision or plugin_uploads.digest(files) != revision:
                    raise ValueError("Simulator changed")
                packages.append({"kind": "simulator", "name": name, "digest": revision, "files": files})
            elif folder.name.startswith("upload-"):
                raise ValueError("Review this simulator on the shared site first")
        return packages
    except OSError:
        raise ValueError("Package unavailable") from None
    finally:
        shared_catalog_root.reset(scope)


def describe(server, review, *, admin):
    available = server.jobs.availability(TRIAL) in ("ready", "busy")
    review["can_trial"] = available
    if available:
        check = "An isolated worker will check this version." if admin else "This version must pass an isolated check."
        review["warning"] = f"Only approve code you trust. {check} If it passes, everyone can use it."
    else:
        review["warning"] = TRIAL_UNAVAILABLE if admin else public_wait(TRIAL_UNAVAILABLE)


def _validate(catalog, package, groups):
    # Worker start is a separate HTTP request, outside the Workspace context.
    if catalog is None or catalog.is_symlink() or package["kind"] not in ("attack", "simulator"):
        raise ValueError("Missing shared catalog")
    scope = shared_catalog_root.set(catalog)
    try:
        files = package["files"]
        manifest, current = plugin_uploads.check_package(files, package["kind"])
        if (manifest["name"] != package["name"] or current != groups
                or plugin_uploads.digest(files) != package["digest"]):
            raise ValueError("Review changed")
        return True
    finally:
        shared_catalog_root.reset(scope)


def submit(server, session):
    if session.trial:
        raise RequestError(409, "A trial is already in progress.")
    package = {key: session.review[key] for key in ("kind", "name", "digest", "files")}
    groups = session.review.get("attack_types")
    catalog = server.catalog_root

    def validate():
        return _validate(catalog, package, groups)

    try:
        validate()
    except (RequestError, OSError, ValueError):
        raise RequestError(409, "The reviewed plugin is no longer valid. Review the ZIP again.") from None
    ticket = secrets.token_hex(16)
    server.jobs.submit(session, ticket, [JobSpec(TRIAL, package, kind="trial", timeout=5, validate=validate)])
    session.trial = ticket, package
    return {"id": ticket}


@contextmanager
def _reviewer(handler):
    server = handler.server
    token, session = handler.workspace_session
    with server.pool.transaction() as db, server.current_session(token, session):
        server.accounts.checked_account(db, session)
        if session.role not in ("admin", "moderator"):
            raise RequestError(403, "Only an admin or moderator can install a plugin.")
        if server.jobs.availability(TRIAL, db=db) not in ("ready", "busy"):
            if session.role != "admin":
                raise RequestError(409, "The check passed, but the plugin remains disabled. " + public_wait(TRIAL_UNAVAILABLE))
            raise RequestError(409, "The isolated check passed, but no eligible worker remains. "
                                    "The plugin is disabled. Review the ZIP again when a worker is available.")
        yield


def _publish(handler, package, groups):
    catalog = handler.server.catalog_root
    if shared_catalog_root.get() != catalog or catalog.is_symlink() or package["kind"] not in ("attack", "simulator"):
        raise ValueError("Missing shared catalog")
    catalog.mkdir(mode=0o700, exist_ok=True)
    simulator = package["kind"] == "simulator"
    root = catalog / ("simulators" if simulator else "test_plugins")
    files, revision = package["files"], package["digest"]
    with tempfile.TemporaryDirectory(dir=catalog) as temporary:
        folder = Path(temporary) / ("upload-" + revision)
        folder.mkdir()
        for name, source in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.encode())
        # Serialize with attack type changes before checking their current definitions.
        with plugin_uploads.publication(catalog):
            _validate(catalog, package, groups)
            root.mkdir(exist_ok=True)
            if files_sha256(folder_files(folder)) != revision or (root / folder.name).exists():
                raise ValueError("Package changed")
            with _reviewer(handler):
                folder.rename(root / folder.name)
    return {"name": package["name"], "digest": revision, "trial": "The isolated check passed."}


def poll(handler, session, body):
    if not session.trial or body != {"id": session.trial[0]}:
        raise RequestError(404, "No matching plugin trial in this session.")
    ticket, package = session.trial
    jobs = handler.server.jobs
    row, = jobs.status(session, ticket)
    if row["status"] in ("queued", "preparing", "running", "stopping"):
        reason = row["reason"] if session.role == "admin" else public_wait(row["reason"])
        return 200, {"status": row["status"], "reason": reason}
    review = session.review
    session.trial = session.review = None
    if (row["status"] == "complete" and jobs.result(session, ticket, 0) == {"passed": True}
            and review and all(review[key] == value for key, value in package.items())):
        try:
            return 201, _publish(handler, package, review.get("attack_types"))
        except (OSError, ValueError):
            raise RequestError(409, "Cannot enable this version. Review the ZIP again.") from None
    if row["status"] == "invalid":
        changed = "worker requirements" if session.role == "admin" else "test requirements"
        raise RequestError(409, f"The plugin or {changed} changed. The plugin remains disabled. Review the ZIP again.")
    retry = ("When an isolated worker is available, review the ZIP again." if session.role == "admin"
             else "If the package looks correct, review the ZIP again later.")
    raise RequestError(409, "The isolated check did not pass. The plugin remains disabled. "
                            "Check the source and dependencies. The trial must finish in 5 seconds. " + retry)
