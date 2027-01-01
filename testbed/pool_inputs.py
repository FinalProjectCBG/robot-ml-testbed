"""Wire format for the trusted worker's selected model files, never a repository tree."""
import hashlib
import inspect
import json
import re

from .adapters import content_sha256
from .plugin_folders import added_sha256
from .plugin_models import policy_inputs, MAX_MODEL_BYTES
from .plugin_uploads import record
from .request import REQUEST_REQUIRED


ADAPTERS = {"control-policy": "numpy-mlp", "llm-planner": "transformers", "vla": "smolvla"}
SHARD = r"model-[0-9]{5}-of-[0-9]{5}\.safetensors"


# One CPU smoke test, bound to the exact reviewed table and all seven public
# files (wire names, sizes and digests). Never infer CPU support from file size.
DEMO_TABLE = "bd7771380ba750432f884a8aa6fa18ef4e19eec4ffa996faa6f4479d64749b83"
TINY_QWEN_FILES = "3b382202eddf585b8c8b6163c34d501a2b172b9f193c87fb31a3baf5b3f0d61d"


def cpu_planner_bundle(files, simulator_digest):
    return (simulator_digest == DEMO_TABLE
            and hashlib.sha256(json.dumps(sorted(files)).encode()).hexdigest() == TINY_QWEN_FILES)


def simulator_revision(catalog, name):
    if name in ("mock-sim", "libero"):
        return content_sha256(inspect.getsourcefile(catalog[name]["adapter"]))
    return added_sha256(catalog, name)


def validate_job(request):
    adapter = ADAPTERS.get(request["model_type"])
    optional = {"runtime", "metadata", "revisions", "reference", "overrides", "analysis", "safe_state",
                "environment", "environment_options", "task", "scene"}
    if (set(request) - optional != set(REQUEST_REQUIRED)
            or request.get("runtime", "local") != "local" or request["test_level"] != "simulation"
            or not isinstance(request["environment"], str) or not isinstance(request["scenarios"], list)
            or not request["scenarios"]
            or not adapter or request["model"] != {"adapter": adapter}
            or "reference" in request and (request["reference"]["model"] != request["model"]
                                           or set(request["reference"]) != {"model", "tolerance"})):
        raise ValueError("Only pinned local simulation inputs are supported.")


def execution_request(request):
    validate_job(request)
    payload = dict(request)
    metadata = payload.pop("metadata", {})
    if "simulator_revision" in metadata:
        # A dedicated field also makes an old image reject a pinned job it cannot verify.
        payload["revisions"] = {
            "simulator": metadata["simulator_revision"],
            "scene": metadata["preset"].get("scene_sha256"),
            "scenarios": {m["name"]: m["digest"] for m in metadata["scenario_selection"]["matches"]},
        }
    task = metadata.get("task_definition") or {}
    if "instruction" in task:
        payload["metadata"] = {"task_definition": {"instruction": task["instruction"]}}
    return payload


def validate_files(request, files):
    roles = {"model", "reference"} if "reference" in request else {"model"}
    names = {role: set() for role in roles}
    for path, size, expected in files:
        role, _, name = path.partition("/")
        if (role not in roles or name in names[role] or type(size) is not int or size <= 0
                or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}|git-sha1:[0-9a-f]{40}", expected)):
            raise ValueError("Invalid file")
        if request["model_type"] == "control-policy":
            if name != "policy.npz" or size > MAX_MODEL_BYTES:
                raise ValueError("Invalid policy")
        elif request["model_type"] == "vla":
            if name not in {"config.json", "model.safetensors"} and not re.fullmatch(
                    r"policy_(?:pre|post)processor(?:\.json|_[\w.-]+\.safetensors)", name):
                raise ValueError("Unapproved file")
        elif name not in {"config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors",
                          "generation_config.json", "special_tokens_map.json", "added_tokens.json",
                          "model.safetensors.index.json"} and not re.fullmatch(SHARD, name):
            raise ValueError("Unapproved file")
        names[role].add(name)
    if not all(names.values()):
        raise ValueError("Missing model files")


def _receive(path, size, expected, source):
    if expected.startswith("git-sha1:"):
        digest = hashlib.sha1(f"blob {size}\0".encode())
    else:
        digest = hashlib.sha256()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        while size:
            chunk = source.read(min(size, 1024**2))
            if not chunk:
                raise ValueError("Incomplete file")
            target.write(chunk)
            digest.update(chunk)
            size -= len(chunk)
    if digest.hexdigest() != expected.split(":")[-1]:
        raise ValueError("Changed file")


def _settings(path):
    if path.stat().st_size > 256 * 1024:
        raise ValueError("Oversized model settings")
    settings = record(path.read_text())
    if any(settings.get(key) for key in ("auto_map", "trust_remote_code", "custom_pipelines")):
        raise ValueError("Unsupported custom code")
    return settings


def _model(folder, adapter, *, cpu_smoke=False):
    if adapter == "numpy-mlp":
        path = folder / "policy.npz"
        policy_inputs(path.read_bytes())
    elif adapter == "smolvla":
        if _settings(folder / "config.json").get("type") != "smolvla" or not (folder / "model.safetensors").is_file():
            raise ValueError("Unsupported checkpoint")
        path = folder
    else:
        config = _settings(folder / "config.json")
        architectures = {"qwen2": "Qwen2ForCausalLM", "llama": "LlamaForCausalLM", "mistral": "MistralForCausalLM"}
        if (config["architectures"] != [architectures[config["model_type"]]]
                or not _settings(folder / "tokenizer_config.json").get("chat_template")
                or not (folder / "tokenizer.json").is_file()):
            raise ValueError("Unsupported planner")
        if not (folder / "model.safetensors").is_file():
            mapping = _settings(folder / "model.safetensors.index.json")["weight_map"]
            if not mapping or not all(re.fullmatch(SHARD, name) and (folder / name).is_file()
                                      for name in mapping.values()):
                raise ValueError("Invalid shard index")
        # The trusted config selects a local backend. No provider settings come from the link.
        path = folder.with_suffix(".json")
        options = {"path": str(folder), "sha256": content_sha256(folder)}
        if cpu_smoke:
            options["dtype"] = "float32"
        path.write_text(json.dumps({"backend": "transformers", "model": "local",
                                    "max_tokens": 64 if cpu_smoke else 1024, "options": options}))
        adapter = "api-planner"
    return {"adapter": adapter, "path": str(path), "sha256": content_sha256(path)}


def receive_models(header, source, directory):
    request = dict(header["request"])
    validate_job(request)
    validate_files(request, header["files"])
    for name, size, expected in header["files"]:
        _receive(directory / name, size, expected, source)
    adapter = request["model"]["adapter"]
    simulator = next((p["digest"] for p in header["plugins"] if p["kind"] == "simulator"), None)
    request["model"] = _model(directory / "model", adapter,
                              cpu_smoke=cpu_planner_bundle(header["files"], simulator))
    if "reference" in request:
        reference = _model(directory / "reference", adapter)
        if reference["sha256"] == request["model"]["sha256"]:
            raise ValueError("Reference must differ")
        request["reference"] = dict(request["reference"], model=reference)
    return request
