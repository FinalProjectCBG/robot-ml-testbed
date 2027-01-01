"""Model link selection in the shared Workspace only."""
import re
import secrets

from . import model_sources
from .plugin_ui import RequestError


def catalog(source):
    if source is None:
        return {}
    if not isinstance(source, dict):
        raise ValueError("Expected model names and public links.")
    names = set()
    for name, link in source.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,95}", name)
                or name != name.strip() or name.casefold() in names or not isinstance(link, str)):
            raise ValueError("Choose a unique display name for each model link.")
        names.add(name.casefold())
        model_sources.location(link)
    return dict(source)


def _message(names, text):
    # Only a single model choice is understood. Never forward free text to a provider.
    choice = re.sub(r"^(?:please )?(?:test|try|select|use|choose) (?:model )?", "", text.strip(), flags=re.I)
    for name in names:
        if name.casefold() in (text.strip().casefold(), choice.casefold()):
            return {"name": name}
    links = [word for word in text.split() if "://" in word]
    if len(links) == 1:
        return {"link": links[0]}
    raise RequestError(400, "Send one named model or public Hugging Face or GitHub link.")


def checkpoints(session):
    return [{"id": key, "checkpoint": item["checkpoint"], "size": item["size"]}
            for key, (_, _, item) in session.checkpoints.items()]


def bind_model(draft, previous, identity):
    """Keep references and task pairings with the selected revision."""
    if previous in draft.get("models", []):
        draft["models"] = [identity if key == previous else key for key in draft["models"]]
    for pair in draft.get("pairings", []):
        if pair["model"] == previous:
            pair["model"] = identity
    references = draft.get("references", {})
    if previous in references:
        references[identity] = references.pop(previous)


def select(server, session, body):
    if len(body) != 1 or not isinstance(next(iter(body.values())), str):
        raise RequestError(400, "Choose one public model link.")
    if "discard" in body:
        if body["discard"] not in session.checkpoints:
            raise RequestError(409, "This selection changed. Refresh Workspace.")
        session.checkpoints.clear()
        return {}
    if "choice" not in body:
        session.checkpoints.clear()
    session.pending = None
    if "message" in body:
        body = _message(server.named_models, body["message"])
    name = body.get("name")
    if name is not None:
        if name not in server.named_models:
            raise RequestError(400, "Choose a named model from the list.")
        body = {"link": server.named_models[name]}
    update = body.get("update")
    if "choice" in body:
        if body["choice"] not in session.checkpoints:
            raise RequestError(409, "Check the link again before choosing a checkpoint.")
        link, name, manifest = session.checkpoints[body["choice"]]
    elif "link" in body or update is not None:
        if update is not None and update not in session.model_links:
            raise RequestError(404, "Select a linked model from this session.")
        if update:
            link, name = session.model_links[update]
        else:
            link = body["link"]
        try:
            candidates = model_sources.resolve(link, metadata=server.model_metadata)
        except model_sources.SourceError as error:
            raise RequestError(400, str(error)) from None
        if update:
            path = session.models[update]["manifest"]["checkpoint"]
            candidates = [item for item in candidates if item["checkpoint"] == path]
            if not candidates:
                raise RequestError(409, "That checkpoint is no longer available. Check the link again.")
            del session.models[update], session.model_links[update]
        if len(candidates) > 1:
            session.checkpoints = {secrets.token_hex(16): (link, name, candidate) for candidate in candidates}
            return {"choices": checkpoints(session)}
        manifest, = candidates
    else:
        raise RequestError(400, "Choose one public model link.")
    session.checkpoints.clear()
    identity = secrets.token_hex(16)
    family = {"numpy-mlp": "control-policy", "smolvla": "vla", "transformers": "llm-planner"}[manifest["adapter"]]
    model = {"id": identity, "name": name or manifest["repository"], "model_type": family,
             "manifest": manifest, "adapter": manifest["adapter"]}
    session.model_links[identity] = link, name
    session.models[identity] = model
    if update:
        session.chat_turn = None
        bind_model(session.draft, update, identity)
    return {"model": model}
