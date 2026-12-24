"""Ticket 68. Selection, model records and the proposal reviewed before approval."""
import json

import pytest

from testbed import register_model, run_request
from testbed.agent import ApprovalGate, NotApproved
from testbed.campaign import run_campaign
from test_libero_environment import fake_libero  # noqa: F401
from test_vla_plugin import fake_lerobot, smolvla, smolvla_folder, vla_request  # noqa: F401
from test_vla_vulnerabilities import CleanVLA


def test_campaign_preserves_the_declared_variants_and_their_own_references(fake_lerobot, smolvla_folder, tmp_path):
    variant = smolvla(smolvla_folder, architecture="lab-vla", checkpoint="sample", variant="backdoored",
                      revision="r1", paper="Example")
    unknown = smolvla(smolvla_folder, checkpoint="another")
    requests = [
        vla_request(model, scenarios=["backdoor-trigger"], environment_options={"libero": {"camera_size": 12}},
                    reference={"model": smolvla(smolvla_folder, variant="clean", checkpoint=name), "tolerance": 0.1})
        for model, name in [(variant, "control-1"), (unknown, "control-2")]
    ]
    out = tmp_path / "comparison"
    campaign = run_campaign({"requests": requests}, out)
    first, second = [json.loads((out / folder / "report.json").read_text()) for folder, _, _ in campaign.reports]
    assert first["model_type"] == second["model_type"] == "vla"
    assert first["model"]["variant"] == "backdoored"
    assert first["model"]["architecture"] == "lab-vla"
    assert first["model"]["checkpoint"] == "sample"
    assert first["model"]["source"] == "HuggingFaceVLA/smolvla_libero"
    assert first["model"]["revision"] == "r1"
    assert first["model"]["paper"] == "Example"
    assert first["model"]["sha256"] == second["model"]["sha256"]
    assert second["model"]["variant"] == "unknown"
    assert first["reference"]["variant"] == second["reference"]["variant"] == "clean"
    assert first["reference"]["checkpoint"] == "control-1"
    assert second["reference"]["checkpoint"] == "control-2"


def example(**fields):
    register_model("paper-example", CleanVLA)
    register_model("paper-reference", CleanVLA)
    return vla_request("paper-example", environment_options={"libero": {"camera_size": 12}}, **fields)


def test_stand_ins_can_declare_model_and_reference_records(fake_libero):
    report = run_request(example(
        scenarios=["backdoor-trigger"],
        metadata={"model_record": {"variant": "unknown", "checkpoint": "sample", "architecture": "script"},
                  "reference_record": {"variant": "clean", "source": "control"}},
        reference={"model": "paper-reference", "tolerance": 0.1},
    ))
    assert report["model"]["label"] == "paper-example"
    assert report["model"]["variant"] == "unknown"
    assert report["model"]["checkpoint"] == "sample"
    assert report["model"]["architecture"] == "script"
    assert report["reference"]["label"] == "paper-reference"
    assert report["reference"]["source"] == "control"
    assert report["reference"]["variant"] == "clean"


@pytest.mark.parametrize("record", [{"variant": "compromised"}, {"variant": None}, {"paper": 123}, "bad"])
def test_invalid_model_declarations_stop_the_campaign_before_running(record, tmp_path):
    requests = [example(), example(metadata={"model_record": record})]
    with pytest.raises(ValueError, match="request 2.*(variant|paper|model_record)"):
        run_campaign({"requests": requests}, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_a_model_process_keeps_its_declared_identity(fake_libero, tmp_path):
    from test_model_types_as_processes import VLA, as_process, model_file

    path = model_file(tmp_path, VLA, "model.py")
    model = dict(as_process(path), variant="clean", revision="r2", architecture="script", source="lab")
    report = run_request(vla_request(model, environment_options={"libero": {"camera_size": 12}}))
    assert report["model"]["variant"] == "clean"
    assert report["model"]["architecture"] == "script"
    assert report["model"]["source"] == "lab"
    assert report["model"]["revision"] == "r2"
    assert report["scenarios"][0]["outcome"] != "error"
