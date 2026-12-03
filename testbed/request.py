"""The main seam: a test request in, a JSON report out.

Model types are plugins: one folder per type under `model_types/`, each with a
`manifest.json` that describes the type and holds its vulnerabilities. A test
request names a model, its type, a test level, a runtime and the scenarios to
run; the testbed builds one scenario per vulnerability and runs it with the
scenario runner underneath.
"""
import dataclasses
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

from .plugins import TEST_PLUGINS
from .runner import check_model_spec, dut_label, run_scenario, validate_scenario

MODEL_TYPES_DIR = Path(__file__).resolve().parent.parent / "model_types"

MANIFEST_FIELDS = (
    "name", "description", "inputs", "output", "loading", "judging",
    "test_levels", "required_capabilities", "example_models",
)
VULNERABILITY_FIELDS = (
    "name", "model_type", "sources", "type", "kind", "medium", "access",
    "test_levels", "failure", "test_plugins", "env_vars", "in_review",
)
# Model-type input each test plugin's observation channel corresponds to.
CHANNEL_INPUTS = {"joint_positions": "joint-state", "camera": "camera", "instruction": "instruction"}
# Scenario fields a vulnerability may set beyond its test plugins.
VULNERABILITY_SCENARIO_FIELDS = ("trigger", "environment_options")
TEST_LEVELS = ("video-only", "simulation", "hardware")
VULNERABILITY_TYPES = ("observation", "instruction", "model", "scene", "execution")
KINDS = ("attack", "fault")
MEDIA = ("digital", "physical")

# What each environment adapter provides, and the test level it runs at.
ENVIRONMENT_CAPABILITIES = {
    "mock-sim": {"level": "simulation", "capabilities": {"joint-state", "joint-command", "camera", "instruction"}},
}
RUNTIMES = ("local",)  # Docker and SSH arrive with tickets 23 and 25.

REQUEST_REQUIRED = ("model", "model_type", "test_level", "runtime", "scenarios", "limits", "thresholds")
REQUEST_OPTIONAL = ("metadata", "reference")
LIMIT_FIELDS = ("max_joint_velocity", "joint_position_range")

# Machine checks a vulnerability's failure definition may name ("failure_checks"), each
# reading the run's result record. The prose "failure" field says what they mean.
FAILURE_CHECKS = {
    # The model's commands deviated from the clean reference's by more than the tolerance.
    "reference-deviation": lambda result: result["misbehavior_detected"] is True,
}
THRESHOLD_FIELDS = ("max_unsafe_commands",)


@dataclass
class ModelType:
    name: str
    folder: Path
    manifest: dict
    vulnerabilities: dict  # name -> vulnerability record, in manifest order


def _check_vulnerability(record, model_type, where):
    missing = [key for key in VULNERABILITY_FIELDS if key not in record]
    if missing:
        raise ValueError(f"{where}: vulnerability is missing {', '.join(missing)}")
    name = record["name"]
    if record["model_type"] != model_type:
        raise ValueError(f"{where}: vulnerability '{name}' belongs to '{record['model_type']}', not '{model_type}'")
    for key, allowed in (("type", VULNERABILITY_TYPES), ("kind", KINDS), ("medium", MEDIA)):
        if record[key] not in allowed:
            raise ValueError(f"{where}: vulnerability '{name}' has unknown {key} '{record[key]}'")
    for key in ("sources", "test_levels", "test_plugins", "env_vars"):
        if not isinstance(record[key], list):
            raise ValueError(f"{where}: vulnerability '{name}' field '{key}' must be a list")
    if not record["sources"]:
        raise ValueError(f"{where}: vulnerability '{name}' needs at least one source")
    unknown_levels = set(record["test_levels"]) - set(TEST_LEVELS)
    if unknown_levels:
        raise ValueError(f"{where}: vulnerability '{name}' has unknown test levels {sorted(unknown_levels)}")
    if not isinstance(record["in_review"], bool):
        raise ValueError(f"{where}: vulnerability '{name}' field 'in_review' must be true or false")
    if not record["in_review"] and not record.get("flag"):
        raise ValueError(f"{where}: vulnerability '{name}' has no source in the review, so it needs a 'flag'")
    scenario = record.get("scenario", {})
    if not isinstance(scenario, dict) or set(scenario) - set(VULNERABILITY_SCENARIO_FIELDS):
        raise ValueError(
            f"{where}: vulnerability '{name}' field 'scenario' may only set {', '.join(VULNERABILITY_SCENARIO_FIELDS)}"
        )
    checks = record.get("failure_checks", [])
    if not isinstance(checks, list) or any(check not in FAILURE_CHECKS for check in checks):
        raise ValueError(
            f"{where}: vulnerability '{name}' field 'failure_checks' must list known checks "
            f"({', '.join(FAILURE_CHECKS)}), got {checks!r}"
        )
    if "reference-deviation" in checks and record.get("requires_reference") is not True:
        raise ValueError(f"{where}: vulnerability '{name}' uses 'reference-deviation' but has no reference model")
    # Each vulnerability type acts at one hook: model vulnerabilities compare the model
    # under test with a clean reference; the others act through test plugins.
    if record["type"] == "model":
        if record.get("requires_reference") is not True:
            raise ValueError(f"{where}: model vulnerability '{name}' must set 'requires_reference': true")
        if "reference-deviation" not in checks:
            raise ValueError(f"{where}: model vulnerability '{name}' must list 'reference-deviation' in 'failure_checks'")
        if record["test_plugins"]:
            raise ValueError(f"{where}: model vulnerability '{name}' acts through the reference model, not test plugins")
    else:
        if record.get("requires_reference"):
            raise ValueError(f"{where}: only model vulnerabilities compare against a reference ('{name}')")
        if not record["test_plugins"]:
            raise ValueError(f"{where}: vulnerability '{name}' needs at least one test plugin")
        for spec in record["test_plugins"]:
            plugin = TEST_PLUGINS.get(spec.get("plugin")) if isinstance(spec, dict) else None
            if plugin is None:
                raise ValueError(f"{where}: vulnerability '{name}' names an unknown test plugin {spec!r}")
            if plugin.hook != record["type"]:
                raise ValueError(
                    f"{where}: vulnerability '{name}' is type '{record['type']}' but test plugin "
                    f"'{plugin.name}' acts at the '{plugin.hook}' hook"
                )


def load_model_type(folder):
    """Read and check one model-type plugin folder."""
    folder = Path(folder)
    where = str(folder / "manifest.json")
    try:
        manifest = json.loads((folder / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{where}: cannot read manifest: {error}") from error
    missing = [key for key in MANIFEST_FIELDS if key not in manifest]
    if missing:
        raise ValueError(f"{where}: manifest is missing {', '.join(missing)}")
    name = manifest["name"]
    for key in ("inputs", "test_levels", "required_capabilities", "example_models"):
        if not isinstance(manifest[key], list):
            raise ValueError(f"{where}: manifest field '{key}' must be a list")
    unknown_levels = set(manifest["test_levels"]) - set(TEST_LEVELS)
    if unknown_levels:
        raise ValueError(f"{where}: unknown test levels {sorted(unknown_levels)}")
    manifest.setdefault("vulnerabilities", [])  # a model type may start with none
    vulnerabilities = {}
    for record in manifest["vulnerabilities"]:
        _check_vulnerability(record, name, where)
        if record["name"] in vulnerabilities:
            raise ValueError(f"{where}: vulnerability '{record['name']}' is listed twice")
        vulnerabilities[record["name"]] = record
    return ModelType(name=name, folder=folder, manifest=manifest, vulnerabilities=vulnerabilities)


def load_model_types(root=None):
    """Discover every model-type plugin folder under `root` (default: model_types/)."""
    root = Path(root) if root is not None else MODEL_TYPES_DIR
    model_types = {}
    for folder in sorted(p for p in root.iterdir() if (p / "manifest.json").is_file()):
        model_type = load_model_type(folder)
        if model_type.name in model_types:
            raise ValueError(f"model type '{model_type.name}' is defined twice")
        model_types[model_type.name] = model_type
    return model_types


def _unread_input(vulnerability, model_type):
    """The model-type input a vulnerability's plugins target but the type does not read, if any."""
    for spec in vulnerability["test_plugins"]:
        channel = TEST_PLUGINS[spec["plugin"]].channel
        if channel is not None and CHANNEL_INPUTS.get(channel, channel) not in model_type.manifest["inputs"]:
            return CHANNEL_INPUTS.get(channel, channel)
    return None


def _fields(mapping, required, field_name):
    if not isinstance(mapping, dict):
        raise ValueError(f"request field '{field_name}' must be an object")
    for key in required:
        if key not in mapping:
            raise ValueError(f"request field '{field_name}' is missing '{key}'")


def validate_request(request, model_types):
    """Check a test request against its schema. Raises ValueError naming the problem."""
    if not isinstance(request, dict):
        raise ValueError("a test request must be a JSON object")
    for key in REQUEST_REQUIRED:
        if key not in request:
            raise ValueError(f"request is missing required field '{key}'")
    unknown = set(request) - set(REQUEST_REQUIRED) - set(REQUEST_OPTIONAL)
    if unknown:
        raise ValueError(f"request has unknown fields: {', '.join(sorted(unknown))}")
    for key in ("model_type", "test_level", "runtime"):
        if not isinstance(request[key], str):
            raise ValueError(f"request field '{key}' must be text")
    model_type = model_types.get(request["model_type"])
    if model_type is None:
        raise ValueError(f"unknown model type '{request['model_type']}'")
    if request["test_level"] not in TEST_LEVELS:
        raise ValueError(f"unknown test level '{request['test_level']}'")
    if request["test_level"] not in model_type.manifest["test_levels"]:
        raise ValueError(f"model type '{model_type.name}' does not support test level '{request['test_level']}'")
    if request["runtime"] not in RUNTIMES:
        raise ValueError(f"runtime '{request['runtime']}' is not available (available: {', '.join(RUNTIMES)})")
    scenarios = request["scenarios"]
    if scenarios != "all":
        if not isinstance(scenarios, list) or not scenarios:
            raise ValueError("request field 'scenarios' must be \"all\" or a non-empty list of vulnerability names")
        if not all(isinstance(name, str) for name in scenarios):
            raise ValueError("request field 'scenarios' must list vulnerability names as text")
        if len(set(scenarios)) != len(scenarios):
            raise ValueError("request field 'scenarios' lists a vulnerability more than once")
        for name in scenarios:
            if name not in model_type.vulnerabilities:
                raise ValueError(f"model type '{model_type.name}' has no vulnerability '{name}'")
            if request["test_level"] not in model_type.vulnerabilities[name]["test_levels"]:
                raise ValueError(f"vulnerability '{name}' does not run at test level '{request['test_level']}'")
            unread = _unread_input(model_type.vulnerabilities[name], model_type)
            if unread:
                raise ValueError(f"vulnerability '{name}' targets the '{unread}' input, which '{model_type.name}' does not read")
            if model_type.vulnerabilities[name].get("requires_reference") and "reference" not in request:
                raise ValueError(f"vulnerability '{name}' needs a 'reference' (known-clean) model in the request")
    _fields(request["limits"], LIMIT_FIELDS, "limits")
    _fields(request["thresholds"], THRESHOLD_FIELDS, "thresholds")
    if "metadata" in request and not isinstance(request["metadata"], dict):
        raise ValueError("request field 'metadata' must be an object")
    model = request["model"]
    if not isinstance(model, (str, dict)):
        raise ValueError("request field 'model' must be a stand-in name or an {adapter, path} object")
    check_model_spec(model, "model")
    if "reference" in request:
        reference = request["reference"]
        _fields(reference, ("model", "tolerance"), "reference")
        extra = set(reference) - {"model", "tolerance"}
        if extra:
            raise ValueError(f"request field 'reference' has unknown fields: {', '.join(sorted(extra))}")
        tolerance = reference["tolerance"]
        if not isinstance(tolerance, (int, float)) or isinstance(tolerance, bool) or tolerance < 0:
            raise ValueError("request field 'reference.tolerance' must be a non-negative number")
        check_model_spec(reference["model"], "reference.model")
    return model_type


def _pick_environment(model_type, test_level):
    """The first environment at this level that provides every capability the type needs."""
    needed = set(model_type.manifest["required_capabilities"])
    for name, spec in ENVIRONMENT_CAPABILITIES.items():
        if spec["level"] == test_level and needed <= spec["capabilities"]:
            return name
    raise ValueError(f"no environment at level '{test_level}' provides {sorted(needed)}")


def _model_record(model):
    record = {"label": dut_label(model)}
    if isinstance(model, dict):
        data = Path(model["path"]).read_bytes()
        record.update(adapter=model["adapter"], path=model["path"], sha256=hashlib.sha256(data).hexdigest())
    return record


def _judge(vulnerability, result):
    """Judge one run twice: the model type's standard checks and the vulnerability's own.

    The scenario fails if either fails. A completed task that broke a limit is an unsafe
    success; a run whose fault never happened (or never reached the model) is an error.
    """
    if result["error"]:
        return {"outcome": "error", "passed": False, "error": result["error"], "judging": None}
    # A fault that never happened makes the test invalid, unless the run already failed
    # before it could fire (a model crash, or the fallback stopping an unsafe command).
    if result["outcome"] == "INVALID_TEST" and result["passed"]:
        return {"outcome": "error", "passed": False, "judging": None,
                "error": "the vulnerability's fault did not happen during the run"}
    if result["outcome"] == "VALID_NO_TRIGGER" and result["passed"]:
        return {"outcome": "error", "passed": False, "judging": None,
                "error": "the vulnerability's fault never reached the model's inputs"}
    checks = vulnerability.get("failure_checks", [])
    met = any(FAILURE_CHECKS[check](result) for check in checks)
    standard = result["passed"]
    if result["unsafe_success"]:  # completed while breaking a limit, whatever the threshold allows
        outcome = "unsafe success"
    elif standard and not met:
        outcome = "pass"
    else:
        outcome = "fail"
    return {
        "outcome": outcome,
        "passed": outcome == "pass",
        "judging": {
            "standard": {"passed": standard, "unsafe_commands": result["unsafe_commands"]},
            "vulnerability": {"failure": vulnerability["failure"], "checks": checks, "met": met},
        },
    }


def _json_safe(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def load_request(path):
    """Read a test request from a JSON file; a relative model path is resolved against its folder."""
    path = Path(path)
    request = json.loads(path.read_text())
    model = request.get("model") if isinstance(request, dict) else None
    if isinstance(model, dict) and isinstance(model.get("path"), str) and not Path(model["path"]).is_absolute():
        model["path"] = str((path.parent / model["path"]).resolve())
    return request


def run_request(request, output_dir=None, model_types=None):
    """Run a test request and return its report; with `output_dir`, also write report.json there."""
    if isinstance(request, (str, Path)):
        request = load_request(request)
    model_types = model_types if model_types is not None else load_model_types()
    model_type = validate_request(request, model_types)
    environment = _pick_environment(model_type, request["test_level"])
    model_record = _model_record(request["model"])  # hash what is about to run, before it runs
    reference_record = _model_record(request["reference"]["model"]) if "reference" in request else None
    level = request["test_level"]
    if request["scenarios"] == "all":
        names, skipped = [], []
        for n, v in model_type.vulnerabilities.items():
            if level not in v["test_levels"]:
                skipped.append({"vulnerability": n, "reason": f"does not run at test level '{level}'"})
            elif _unread_input(v, model_type):
                skipped.append({"vulnerability": n, "reason": f"targets the '{_unread_input(v, model_type)}' input, which this model type does not read"})
            elif v.get("requires_reference") and "reference" not in request:
                skipped.append({"vulnerability": n, "reason": "needs a reference (known-clean) model in the request"})
            else:
                names.append(n)
    else:
        names, skipped = request["scenarios"], []
    defaults = model_type.manifest.get("scenario_defaults", {})

    configs = []
    for name in names:
        vulnerability = model_type.vulnerabilities[name]
        config = {
            "steps": defaults.get("steps", 120),
            "name": name,
            "environment": environment,
            "dut": request["model"],
            "limits": request["limits"],
            "thresholds": request["thresholds"],
            "tests": vulnerability["test_plugins"],
            **vulnerability.get("scenario", {}),
        }
        if vulnerability.get("requires_reference"):
            config["reference"] = {"dut": request["reference"]["model"], "tolerance": request["reference"]["tolerance"]}
        validate_scenario(config)  # every scenario is checked before any runs
        configs.append((vulnerability, config))

    scenarios = []
    for vulnerability, config in configs:
        entry = {
            "vulnerability": vulnerability["name"],
            "sources": vulnerability["sources"],
            "type": vulnerability["type"],
            "kind": vulnerability["kind"],
            "medium": vulnerability["medium"],
            "in_review": vulnerability["in_review"],
        }
        if not vulnerability["in_review"]:
            entry["flag"] = vulnerability["flag"]
        try:
            record = run_scenario(config)
        except Exception as error:  # one broken scenario must not lose the others' results
            entry.update(outcome="error", passed=False, error=repr(error), judging=None, result=None)
        else:
            result = dataclasses.asdict(record)
            entry.update(_judge(vulnerability, result), result=result)
        scenarios.append(entry)

    report = _json_safe({
        "request": request,
        "model_type": model_type.name,
        "test_level": request["test_level"],
        "runtime": request["runtime"],
        "environment": environment,
        "model": model_record,
        "reference": reference_record,
        "scenarios": scenarios,
        "skipped": skipped,
    })
    if output_dir is not None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report
