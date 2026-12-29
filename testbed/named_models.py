"""Operator registrations for the private website, separate from user-uploaded policy files."""
import copy
import secrets
from pathlib import Path

from . import plugin_references
from .end_effector import check_limits
from .model_process import RECORD_FIELDS, TIME_LIMITS, check_process_spec
from .plugin_uploads import record
from .processes import check_recipe, check_time_limits


ADAPTERS = {"vla": "smolvla", "llm-planner": "api-planner"}


def registrations(source, machines):
    """Read the trusted catalog once at startup. Models themselves need only exist at proposal time."""
    if source is None:
        return [], []
    if isinstance(source, (str, Path)):
        source = record(Path(source).read_text(encoding="utf-8"))
    if not isinstance(source, dict) or set(source) - {"models", "references"} or not isinstance(source.get("models"), list):
        raise ValueError("Expected a models list.")
    names = set()
    for item in source["models"]:
        if not isinstance(item, dict) or set(item) != {"name", "model_type", "model", "limits"}:
            raise ValueError("Each model needs a name, model type, model record and limits.")
        name, family = item["name"], item["model_type"]
        if (not isinstance(name, str) or not name.strip() or name.strip() != name or not name.isprintable()
                or len(name) > 96 or name.casefold() in names):
            raise ValueError("Choose a unique name for each registered model.")
        names.add(name.casefold())
        if not isinstance(family, str) or family not in ADAPTERS:
            raise ValueError("Choose vla or llm-planner.")
        spec = item["model"]
        if not isinstance(spec, dict) or not isinstance(spec.get("path"), str) or not spec["path"].strip():
            raise ValueError("Supply a model location.")
        if "machine" in spec:
            if "launch_recipe" not in spec:
                raise ValueError("A remote model needs a launch recipe.")
            check_process_spec(spec)
            if spec["machine"] not in machines or spec["machine"] == "local":
                raise ValueError("Choose a remote machine from the permitted list.")
        elif "launch_recipe" in spec:
            if set(spec) - set(RECORD_FIELDS):
                raise ValueError("Unknown model process settings.")
            check_recipe(spec["launch_recipe"])
            check_time_limits(spec.get("time_limits"), TIME_LIMITS, "Model")
        elif (spec.get("adapter") != ADAPTERS[family]
              or set(spec) - {"path", "adapter", "revision", "source"}):
            raise ValueError("Use an adapter for the registered model type.")
        limits = item["limits"]
        if (not isinstance(limits, dict) or set(limits) - {"max_end_effector_speed", "workspace", "forbidden_targets"}
                or family == "llm-planner" and "forbidden_targets" not in limits):
            raise ValueError("Check the registered model's limits.")
        check_limits(limits)
    models = copy.deepcopy(source["models"])
    return models, plugin_references.registrations(source.get("references", []), models)


def add_to_session(session, catalog):
    """Keep paths and commands in a private table. IDs have meaning only inside one session."""
    for item in catalog:
        identity = secrets.token_hex(16)
        session.registered[identity] = item
        session.models[identity] = {"id": identity, "name": item["name"], "model_type": item["model_type"],
                                    "machine": item["model"].get("machine", "local")}


def planner_weights(spec):
    """An open-weights planner's model file is a config. Also bind the local weights it references."""
    from .adapters import content_sha256
    from .local_llm import verified_model_folder

    if spec.get("adapter") == "api-planner":
        config = record(Path(spec["path"]).read_text(encoding="utf-8"))
        if config.get("backend") == "transformers":
            options = config.get("options")
            if not isinstance(options, dict) or not isinstance(options.get("path"), str):
                raise ValueError("Check the planner's model folder.")
            return content_sha256(verified_model_folder(config))
    return None


def remote_identity(machine, spec):
    """Check both locations on the target and identify the file without fetching model data."""
    from .machines import OutsideFolders
    from .remote_read import fingerprint_id

    locations = machine.too_wide([spec["path"], spec["output_folder"]])
    if locations["refused"] or locations["outside"]:
        raise OutsideFolders("Use permitted locations for the model and results.")
    found = machine.model_identity(spec["path"])
    return fingerprint_id(found), found["sha256"]
