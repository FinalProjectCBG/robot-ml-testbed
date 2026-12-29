"""Campaigns: several test requests run together and compared.

A campaign configuration has a `name` and either a base `request` plus a list of
`models` (one request per model: the base request with that model), or a list of
full `requests`, or both. Every request is checked before any runs. Results go to
an output folder:

    campaign.json            the campaign name and, per request, its folder (or the error that stopped it)
    report.md                a comparison rendered from the reports
    NN-<model>/report.json   each request's JSON report: the source of truth
    NN-<model>/report.md     that report rendered
    NN-<model>/runs/...      its step logs

Nothing in report.md or campaign.json is computed outside the reports.
"""
import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

from .environments import load_environments
from .render import render_campaign, render_report
from .request import safe_name, load_model_types, pick_scenarios, run_request, validate_request
from .runner import dut_label

CAMPAIGN_FIELDS = ("name", "request", "models", "requests")


@dataclass
class CampaignResult:
    name: str
    reports: list = field(default_factory=list)  # (folder, report or None, error or None) per request
    report_path: object = None
    index_path: object = None


def _resolve_model(model, base_dir):
    if isinstance(model, dict) and isinstance(model.get("path"), str) and not Path(model["path"]).is_absolute():
        return dict(model, path=str((base_dir / model["path"]).resolve()))
    return model


def _resolve_request(request, base_dir):
    if not isinstance(request, dict):
        return request
    request = dict(request)
    if "model" in request:
        request["model"] = _resolve_model(request["model"], base_dir)
    if isinstance(request.get("reference"), dict) and "model" in request["reference"]:
        request["reference"] = dict(request["reference"], model=_resolve_model(request["reference"]["model"], base_dir))
    return request


def load_campaign(path):
    """Read a campaign file; relative model paths resolve against its folder."""
    path = Path(path)
    campaign = json.loads(path.read_text())
    base = path.parent
    if isinstance(campaign, dict):
        if "request" in campaign:
            campaign["request"] = _resolve_request(campaign["request"], base)
        if isinstance(campaign.get("models"), list):
            campaign["models"] = [_resolve_model(model, base) for model in campaign["models"]]
        if isinstance(campaign.get("requests"), list):
            campaign["requests"] = [_resolve_request(request, base) for request in campaign["requests"]]
    return campaign


def expand_campaign(campaign):
    """The campaign's full, ordered list of test requests."""
    if not isinstance(campaign, dict):
        raise ValueError("a campaign must be a JSON object")
    unknown = set(campaign) - set(CAMPAIGN_FIELDS)
    if unknown:
        raise ValueError(f"campaign has unknown fields: {', '.join(sorted(unknown))}")
    requests = []
    if "models" in campaign:
        if not isinstance(campaign.get("request"), dict):
            raise ValueError("campaign 'models' need a base 'request' to run them with")
        if not isinstance(campaign["models"], list) or not campaign["models"]:
            raise ValueError("campaign 'models' must be a non-empty list")
        for model in campaign["models"]:
            requests.append(dict(copy.deepcopy(campaign["request"]), model=copy.deepcopy(model)))
    elif "request" in campaign:
        requests.append(copy.deepcopy(campaign["request"]))
    if "requests" in campaign:
        if not isinstance(campaign["requests"], list):
            raise ValueError("campaign 'requests' must be a list")
        requests += copy.deepcopy(campaign["requests"])
    if not requests:
        raise ValueError("campaign has no requests")
    return requests


def run_campaign(campaign, output_dir, model_types=None, environments=None):
    """Run every request of a campaign in order, then render the comparison from their reports.

    `environments` are the environment adapters they may use (default: the built-in ones and those added as folders)."""
    if isinstance(campaign, (str, Path)):
        campaign = load_campaign(campaign)
    output_dir = Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"output folder '{output_dir}' is not empty; choose a new one")
    requests = expand_campaign(campaign)
    model_types = model_types if model_types is not None else load_model_types(skip_broken=True)
    environments = environments if environments is not None else load_environments()
    for number, request in enumerate(requests, 1):  # fail before running anything
        try:
            model_type = validate_request(request, model_types, environments, require_baseline=True)
            pick_scenarios(model_type, request, environments)
        except ValueError as error:
            raise ValueError(f"campaign request {number}: {error}") from error

    result = CampaignResult(name=campaign.get("name", "campaign"))
    output_dir.mkdir(parents=True, exist_ok=True)
    for number, request in enumerate(requests, 1):
        folder = f"{number:02d}-{safe_name(dut_label(request['model']).split('/')[-1])}"
        try:
            report = run_request(request, output_dir / folder, model_types=model_types, environments=environments)
        except Exception as error:  # record it and keep going with the other requests
            result.reports.append((folder, None, repr(error)))
            continue
        (output_dir / folder / "report.md").write_text(render_report(report))
        result.reports.append((folder, report, None))

    result.index_path = output_dir / "campaign.json"
    result.index_path.write_text(json.dumps({
        "name": result.name,
        "requests": [{"folder": folder, "error": error} for folder, _, error in result.reports],
    }, indent=2) + "\n")
    result.report_path = output_dir / "report.md"
    result.report_path.write_text(render_campaign(result.name, result.reports))
    return result


def render_campaign_folder(folder):
    """Re-render a campaign's comparison from its output folder alone."""
    folder = Path(folder)
    index = json.loads((folder / "campaign.json").read_text())
    reports = []
    for item in index["requests"]:
        path = folder / item["folder"] / "report.json"
        report = json.loads(path.read_text()) if item["error"] is None else None
        reports.append((item["folder"], report, item["error"]))
    return render_campaign(index["name"], reports)


__all__ = ["CampaignResult", "expand_campaign", "load_campaign", "render_campaign_folder", "run_campaign"]
