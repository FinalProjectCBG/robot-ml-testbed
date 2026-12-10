"""Review round 1 (security): the VLA live view gives the page only PNG data URLs as camera frames.

A step log may be written on a remote machine, by programs the testbed does not control: a camera frame there
that is a web address would make the user's browser fetch it.
"""
import json

import pytest

from testbed.runner import register_model
from test_libero_environment import fake_libero  # noqa: F401
from test_live_views import run_request_in_app, scenario
from test_vla_plugin import vla_request
from test_vla_vulnerabilities import CleanVLA


@pytest.mark.parametrize("frame", [
    "http://attacker.invalid/beacon?run=R1",
    "//attacker.invalid/beacon",
    "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
    "data:image/png;base64,iVBOR\" onerror=\"alert(1)",
    "javascript:alert(1)",
])
def test_a_camera_frame_that_is_not_a_png_data_url_is_not_given_to_the_page(tmp_path, fake_libero, frame):  # noqa: F811
    register_model("vla-test-clean", CleanVLA)
    app, run_id, run = run_request_in_app(tmp_path, vla_request(
        "vla-test-clean", scenarios=["camera-noise"], metadata={"reasons": {"camera-noise": "a noisy camera"}}))
    log = scenario(run, "camera-noise")["step_log"]
    path = app.run_file(run_id, log)
    records = [json.loads(line) for line in path.read_text().splitlines()]
    shown = next(r["camera_frame"] for r in records if r.get("phase") == "model" and r.get("camera_frame"))
    for record in records:  # as a step log written elsewhere could have it
        if record.get("phase") == "model":
            record["camera_frame"] = frame
    records[-1]["camera_frame"] = shown  # a real frame is still shown
    path.write_text("".join(json.dumps(r) + "\n" for r in records))

    live = app.live_view(run_id, log)

    frames = [step["frame"] for step in live["steps"]]
    assert frame not in frames and set(frames[:-1]) == {None}
    assert frames[-1] == shown and shown.startswith("data:image/png;base64,")
