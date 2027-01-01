"""Resolve a public checkpoint from bounded metadata. Never fetch weights here."""
import http.client
import json
import re

from .plugin_models import MAX_MODEL_BYTES


class SourceError(ValueError):
    """An explanation safe to show without response contents or credentials."""


SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}"
REPO = f"{SEGMENT}/{SEGMENT}"
PATH = f"{SEGMENT}(?:/{SEGMENT})*"


def _metadata(url):
    """Only accept URLs assembled here. Do not follow redirects, send credentials or use local proxies."""
    from .plugin_uploads import record

    host, _, path = url.removeprefix("https://").partition("/")
    if host not in ("huggingface.co", "api.github.com", "raw.githubusercontent.com"):
        raise SourceError("Unknown model provider.")
    sha_only = host == "api.github.com" and re.fullmatch(f"repos/{REPO}/commits/{SEGMENT}", path)
    limit = 256 * 1024 if path.endswith(".json") else 2 * 1024 * 1024
    connection = http.client.HTTPSConnection(host, timeout=5)
    try:
        connection.request("GET", "/" + path, headers={
            "Accept": "application/vnd.github.sha" if sha_only else "application/json",
            "User-Agent": "robot-testbed-model-review"})
        response = connection.getresponse()
        if response.status != 200:
            raise SourceError("Public model metadata is unavailable. Check the link and public access.")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise SourceError("Model metadata is too large. Choose a smaller repository.")
        return data.decode("ascii").strip() if sha_only else record(data.decode("utf-8"))
    finally:
        connection.close()


def _hash(text, length):
    if not isinstance(text, str) or not re.fullmatch(f"[a-f0-9]{{{length}}}", text):
        raise SourceError("The provider did not supply a valid revision or file hash.")
    return text


def _file(item):
    path, size = item["rfilename"], item.get("size")
    if not re.fullmatch(PATH, path) or ".." in path:
        raise SourceError("The checkpoint contains an unsafe path.")
    if type(size) is not int or not 0 < size < 2 ** 53:
        raise SourceError("The provider did not supply a bounded download size.")
    if "lfs" in item:
        if not isinstance(item["lfs"], dict) or item["lfs"].get("size") != size:
            raise SourceError("The provider reported conflicting file sizes.")
        digest = "sha256:" + _hash(item["lfs"].get("sha256"), 64)
    else:
        digest = "git-sha1:" + _hash(item.get("blobId"), 40)
    return {"path": path, "size": size, "digest": digest}


def location(link):
    match = re.fullmatch(rf"https://(huggingface\.co|github\.com)/({REPO})"
                         rf"(?:/(tree|blob|resolve)/({SEGMENT})(?:/({PATH}))?)?/?", link)
    if (not match or ".." in link or len(link) > 1024
            or match[3] in ("blob", "resolve") and not match[5]
            or match[1] == "github.com" and match[3] == "resolve"):
        raise SourceError("Use a public Hugging Face or GitHub repository, folder or file link without credentials.")
    if match[3] in ("blob", "resolve") and not (
            match[5].endswith((".npz", ".safetensors")) or match[5].split("/")[-1] == "config.json"):
        raise SourceError("No adapter for this file. Choose a NumPy .npz policy or a supported safetensors model.")
    return match.groups()


def _huggingface(metadata, repository, ref):
    suffix = f"/revision/{ref}" if ref else ""
    source = metadata(f"https://huggingface.co/api/models/{repository}{suffix}?blobs=true")
    if (source["id"] != repository or source["private"] is not False or source["gated"] is not False
            or source.get("disabled")):
        raise SourceError("Choose a public, unrestricted repository.")
    return _hash(source["sha"], 40), source["siblings"]


def _github(metadata, repository, ref):
    base = f"https://api.github.com/repos/{repository}"
    source = metadata(base)
    if (source["full_name"] != repository or source["private"] is not False
            or source["visibility"] != "public" or source.get("disabled")):
        raise SourceError("Choose a public, unrestricted repository.")
    ref = ref or source["default_branch"]
    if not re.fullmatch(SEGMENT, ref) or ".." in ref:
        raise SourceError("Use a link to a public model revision.")
    # Ask for GitHub's SHA-only media type, never a diff or a file patch.
    revision = _hash(metadata(f"{base}/commits/{ref}"), 40)
    commit = metadata(f"{base}/git/commits/{revision}")
    tree = _hash(commit["tree"]["sha"], 40)
    listing = metadata(f"{base}/git/trees/{tree}?recursive=1")
    if commit["sha"] != revision or listing["sha"] != tree or listing["truncated"] is not False:
        raise SourceError("A complete repository listing is required.")
    files = [{"rfilename": entry["path"], "size": entry.get("size"), "blobId": entry.get("sha")}
             for entry in listing["tree"] if entry["type"] == "blob" and entry["mode"] == "100644"]
    return revision, files


def _settings(metadata, source, path, files):
    config = _file(files[path])
    if config["size"] > 256 * 1024 or not config["digest"].startswith("git-sha1:"):
        raise SourceError("Use a small, plain JSON model configuration.")
    repository, revision = source["repository"], source["revision"]
    if source["provider"] == "github":
        url = f"https://raw.githubusercontent.com/{repository}/{revision}/{path}"
    else:
        url = f"https://huggingface.co/{repository}/raw/{revision}/{path}"
    try:
        settings = metadata(url)
    except SourceError:
        # Provider access and response-size failures invalidate discovery.
        raise OSError("Cannot retrieve public checkpoint metadata.") from None
    except (ValueError, RecursionError):
        # A malformed document invalidates only its own checkpoint.
        raise SourceError("Expected a JSON model configuration.") from None
    if not isinstance(settings, dict):
        raise SourceError("Expected a JSON model configuration.")
    if settings.get("auto_map") or settings.get("trust_remote_code") or settings.get("custom_pipelines"):
        raise SourceError("This checkpoint requests repository code. Choose a model using a built-in adapter.")
    return settings


PLANNERS = {"qwen2": "Qwen2ForCausalLM", "llama": "LlamaForCausalLM", "mistral": "MistralForCausalLM"}
SHARD = r"model-[0-9]{5}-of-[0-9]{5}\.safetensors"


def _bundle(metadata, source, folder, files):
    path = folder + "config.json"
    settings = _settings(metadata, source, path, files)
    if "model_type" in settings and not isinstance(settings["model_type"], str):
        raise SourceError("Expected a string model type.")
    names = {path}
    weights = folder + "model.safetensors"
    if settings.get("type") == "smolvla" and settings.get("model_type") in PLANNERS:
        raise SourceError("The adapter is ambiguous. Choose a checkpoint with a single model type.")
    if settings.get("type") == "smolvla":
        adapter = "smolvla"
        names.add(weights)
        names.update(name for name in files if name.startswith(folder) and re.fullmatch(
            r"policy_(?:pre|post)processor(?:\.json|_[\w.-]+\.safetensors)", name[len(folder):]))
    elif settings.get("model_type") in PLANNERS:
        architecture = PLANNERS[settings["model_type"]]
        if settings.get("architectures") != [architecture]:
            raise SourceError("The Transformers planner adapter requires a supported causal language model.")
        adapter = "transformers"
        tokenizer = folder + "tokenizer_config.json"
        if tokenizer not in files or not _settings(metadata, source, tokenizer, files).get("chat_template"):
            raise SourceError("A Transformers planner needs a tokenizer with a chat template.")
        names.update((tokenizer, folder + "tokenizer.json"))
        names.update(folder + name for name in ("generation_config.json", "special_tokens_map.json", "added_tokens.json")
                     if folder + name in files)
        index = folder + "model.safetensors.index.json"
        if weights not in files and index in files:
            mapping = _settings(metadata, source, index, files).get("weight_map")
            if (not isinstance(mapping, dict) or not mapping
                    or not all(isinstance(name, str) and re.fullmatch(SHARD, name) for name in mapping.values())):
                raise SourceError("The planner needs a valid safetensors shard index.")
            names.add(index)
            names.update(folder + name for name in mapping.values())
        else:
            names.add(weights)
    else:
        raise SourceError("No compatible SmolVLA or Transformers planner adapter for this configuration.")
    if names - files.keys():
        raise SourceError("The checkpoint is missing required safetensors or tokenizer files.")
    required = [_file(files[name]) for name in sorted(names)]
    total = sum(file["size"] for file in required)
    if total >= 2 ** 53:
        raise SourceError("The total size exceeds the reviewable download limit.")
    return dict(source, checkpoint=path, adapter=adapter, files=required, size=total)


def resolve(link, *, metadata=None):
    host, repository, kind, ref, target = location(link)
    if metadata is None:
        metadata = _metadata
    try:
        provider = "github" if host == "github.com" else "huggingface"
        lookup = _github if provider == "github" else _huggingface
        revision, files = lookup(metadata, repository, ref)
        if ref and re.fullmatch("[a-fA-F0-9]{40}", ref) and revision != ref.lower():
            raise SourceError("The provider returned a different revision.")
        if len({item["rfilename"] for item in files}) != len(files):
            raise SourceError("The repository contains ambiguous file names.")
        entries = {item["rfilename"]: item for item in files}
        source = {"provider": provider, "repository": repository, "revision": revision}
        direct = kind in ("blob", "resolve")
        if direct and target not in entries:
            raise SourceError("The linked model file was not found.")
        if direct:
            checkpoints = [target if target.endswith(".npz") else target.rpartition("/")[0] + "/config.json"]
            checkpoints = [path.lstrip("/") for path in checkpoints if path.lstrip("/") in entries]
        else:
            checkpoints = [path for path in entries if (not target or path.startswith(target + "/"))
                           and (path.endswith(".npz") or path.split("/")[-1] == "config.json")]
        if len(checkpoints) > 128 or sum(path.endswith(".json") for path in checkpoints) > 8:
            raise SourceError("Too many checkpoints to inspect. Link to a specific folder or file.")
        choices, rejected = [], []
        for path in checkpoints:
            try:
                if path.endswith(".npz"):
                    file = _file(entries[path])
                    if file["size"] > MAX_MODEL_BYTES:
                        raise SourceError("A NumPy policy must fit within 4 MiB.")
                    choices.append(dict(source, checkpoint=path, size=file["size"], adapter="numpy-mlp", files=[file]))
                    continue
                bundle = _bundle(metadata, source, path.removesuffix("config.json"), entries)
                if not direct or target in {file["path"] for file in bundle["files"]}:
                    choices.append(bundle)
            except SourceError as error:
                rejected.append(error)
        if not choices:
            if rejected:
                raise rejected[0]
            raise SourceError("No adapter found. Choose a NumPy .npz policy, SmolVLA or a Transformers planner.")
        return sorted(choices, key=lambda item: item["checkpoint"])
    except SourceError:
        raise
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError, http.client.HTTPException):
        raise SourceError("Public model metadata is unavailable.") from None


def recheck(manifest, *, metadata=None):
    """Rebuild the trusted file list from the pinned revision, never a moving branch."""
    try:
        host = {"github": "github.com", "huggingface": "huggingface.co"}[manifest["provider"]]
        repository = manifest["repository"]
        revision = _hash(manifest["revision"], 40)
        path = manifest["checkpoint"]
        if not re.fullmatch(REPO, repository) or not re.fullmatch(PATH, path):
            raise SourceError("Invalid model source.")
        link = f"https://{host}/{repository}/blob/{revision}/{path}"
        for verified in resolve(link, metadata=metadata):
            if json.dumps(manifest, sort_keys=True) == json.dumps(verified, sort_keys=True):
                return verified
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    raise SourceError("The pinned model is unavailable or changed.")
