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
    "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ==",  # an image, but not a PNG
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


def test_a_step_log_longer_than_any_scenario_is_cut_for_the_live_view_not_sent_whole(tmp_path, fake_libero):  # noqa: F811
    register_model("vla-test-clean", CleanVLA)
    app, run_id, run = run_request_in_app(tmp_path, vla_request(
        "vla-test-clean", scenarios=["camera-noise"], metadata={"reasons": {"camera-noise": "a noisy camera"}}))
    log = scenario(run, "camera-noise")["step_log"]
    path = app.run_file(run_id, log)
    step = next(json.loads(line) for line in path.read_text().splitlines() if json.loads(line).get("phase") == "model")
    path.write_text((json.dumps(step) + "\n") * 20000)  # as a step log written elsewhere could be

    live = app.live_view(run_id, log)

    assert 0 < len(live["steps"]) <= 5000  # chat_ui.MAX_TRACE_STEPS


def test_the_frame_logged_is_the_first_8_bit_camera_image_drawn_as_rgb(tmp_path, monkeypatch):
    """A scene whose observation holds a depth image (floats) before its camera image, which has an alpha channel:
    the step log's frame is the camera image, as RGB."""
    import base64

    from testbed import run_request
    from testbed.model_wrapper import png_pixels
    from test_model_types_as_processes import (SCENE_CAPABILITIES, VLA, in_process, model_file, stub_scene,
                                               vla_request)

    stub_scene(tmp_path, monkeypatch)
    from testbed.environments import ENVIRONMENTS
    entry = ENVIRONMENTS["stub-scene"]

    class DepthAndAlpha(entry["adapter"]):
        def observe(self):
            import numpy as np
            observation = super().observe()
            image = observation.pop("agentview_image")
            alpha = np.zeros(image.shape[:2] + (1,), dtype=np.uint8)
            depth = np.full(image.shape[:2] + (1,), 200.0, dtype=np.float32)  # metres, not pixels
            return dict({"depth": depth, "agentview_image": np.concatenate([image, alpha], axis=2)}, **observation)

    monkeypatch.setitem(ENVIRONMENTS, "stub-scene", dict(entry, adapter=DepthAndAlpha))
    model = in_process(monkeypatch, model_file(tmp_path, VLA, "vla.py"), "vla-file")

    report = run_request(vla_request(model, scenarios=["stale-frames"]), output_dir=tmp_path / "run",
                         environments=SCENE_CAPABILITIES)

    records = [json.loads(line) for line in (tmp_path / "run" / report["baseline"]["step_log"]).read_text().splitlines()]
    frames = [r["camera_frame"] for r in records if r.get("phase") == "model" and r.get("camera_frame")]
    assert frames
    for frame in frames:
        height, width, channels, pixels = png_pixels(base64.b64decode(frame.split(",", 1)[1]))
        assert channels == 3  # RGB: the alpha channel dropped
        assert set(pixels[channels:]) == {0}  # the black camera image (its first pixel changes), not the depth
