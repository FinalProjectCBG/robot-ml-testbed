"""No bytes from an invalid plugin ZIP should leave the browser for review."""
import json
import re
import zipfile

from plugin_page import select_file
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import grid, simulators  # noqa: F401
from test_plugin_uploads import archive, catalog, changed, joint_files  # noqa: F401


def choose(page, kind, data, name="plugin.zip"):
    select_file(page, f"Upload {kind} ZIP", {"name": name, "mimeType": "application/zip", "buffer": data})
    sync_api.expect(page.get_by_label(f"Upload {kind} ZIP")).to_be_enabled()


def sent_zips(page):
    sent = []
    page.on("request", lambda request: sent.append(request.url)
            if request.headers.get("content-type") == "application/zip" else None)
    return sent


def test_browser_blocks_corrupt_or_unsafe_zip_before_upload(page, plugin_site, catalog):
    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    files = joint_files()
    link = zipfile.ZipInfo("link")
    link.external_attr = 0o120777 << 16
    corrupt = bytearray(archive(files))
    corrupt[30 + len(next(iter(files)))] ^= 0x80
    for data, reason in [(b"not a zip", "ZIP"), (bytes(corrupt), "ZIP"), (archive({}), "entries"),
                         (archive({**files, **{f"{i}": "" for i in range(65)}}), "64"),
                         (archive(dict(files, huge=b"x" * (4 * 1024 * 1024 + 1))), "4 MiB"),
                         (archive({**files, "../escape.py": ""}), "path"),
                         (archive({**files, link: "file"}), "links"),
                         (archive({**files, "data": b"\xff"}), "UTF-8"),
                         (archive({**files, "binary.pyc": "x"}), "compiled"),
                         (archive({**files, "data": "", "DATA": ""}), "path")]:
        choose(page, "attack", data)
        assert not sent
        sync_api.expect(page.locator("#feedback")).to_contain_text(re.compile(reason, re.I))
        assert not page.get_by_role("button", name="Enable attack").is_visible()
    choose(page, "attack", archive(files), "renamed.txt")
    assert not sent
    choose(page, "attack", archive({"one/" + k: v for k, v in files.items()}))
    page.get_by_role("button", name="Enable attack").wait_for()
    assert len(sent) == 1 and not list(catalog.iterdir())


def test_missing_or_mismatched_attack_files_never_reach_review(page, plugin_site, catalog):
    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    files = joint_files()
    for invalid, reason in [
        ({"one/manifest.json": "{}", "two/script.py": ""}, "folder"),
        ({"code.py": ""}, "manifest.json"),
        (dict(files, **{"manifest.json": '{"name":"x","name": "y"}'}), "duplicate"),
        (dict(files, **{"manifest.json": "{bad"}), "manifest.json"),
        (changed(files, name="../escape"), "name"),
        (changed(files, module="missing.py"), "module"),
        (changed(files, required_capabilities=True), "required_capabilities"),
        ({k: v for k, v in files.items() if k != "vulnerability.json"}, "vulnerability.json"),
        (changed(files, "vulnerability.json", name="other"), "vulnerability.json"),
        (changed(files, "vulnerability.json", test_plugins=[{"plugin": "wrong"}]), "vulnerability.json"),
        (changed(files, "vulnerability.json", env_vars=["PRIVATE"]), "vulnerability.json"),
        (changed(files, "vulnerability.json", scenario={"trigger": 1}), "vulnerability.json"),
        (grid(), "attack"),
    ]:
        choose(page, "attack", archive(invalid))
        assert not sent
        sync_api.expect(page.locator("#feedback")).to_contain_text(re.compile(reason, re.I))
        assert not page.get_by_role("button", name="Enable attack").is_visible()
    assert not list(catalog.iterdir())


def test_simulator_zip_needs_matching_source_or_a_valid_launch_recipe(page, plugin_site, simulators):
    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    recipe = grid()
    manifest = json.loads(recipe["manifest.json"])
    del manifest["time_limits"], manifest["launch_recipe"]
    manifest.update({"module": "missing.py", "class": "Grid"})
    for invalid, reason in [
        ({"manifest.json": json.dumps(manifest)}, "module"),
        (changed(recipe, module="grid_world.py", **{"class": "Grid"}), "either"),
        (changed(recipe, test_level="hardware"), "simulation"),
        (changed(recipe, capabilities={}), "capabilities"),
        (changed(recipe, action_space="custom"), "action_space"),
        (changed(recipe, options=True), "options"),
        (changed(recipe, time_limits={"start_up": 1, "step": True, "scenario": 1}), "time_limits"),
        (changed(recipe, launch_recipe={"start": ""}), "launch_recipe"),
        (changed(recipe, reference_limits={"max_joint_velocity": 0}), "reference_limits"),
        (joint_files(), "simulator"),
    ]:
        choose(page, "simulator", archive(invalid))
        assert not sent
        sync_api.expect(page.locator("#feedback")).to_contain_text(re.compile(reason, re.I))
        assert not page.get_by_role("button", name="Enable simulator").is_visible()
    # A launch command may use an installed executable without an accompanying Python file.
    installed = changed(recipe, launch_recipe={"start": "demo-simulator"})
    choose(page, "simulator", archive({"manifest.json": installed["manifest.json"]}))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1 and not list(simulators.iterdir())


def test_cancel_review_revokes_previous_approval_even_after_invalid_selection(page, plugin_site, catalog):
    url = plugin_site("moderator")
    page.goto(url)
    sent = sent_zips(page)
    with page.expect_response("**/api/plugins/attack") as response:
        choose(page, "attack", archive(joint_files()))
    digest = response.value.json()["digest"]
    page.get_by_role("button", name="Cancel review").click()
    choose(page, "attack", b"bad zip")
    assert len(sent) == 1 and not page.get_by_role("button", name="Enable attack").is_visible()
    csrf = page.request.get(url + "/api/session").json()["csrf"]
    result = page.request.post(url + "/api/plugins/enable", data={"digest": digest},
                               headers={"Origin": url, "X-CSRF-Token": csrf})
    assert result.status == 409 and not list(catalog.iterdir())


def test_simulator_must_package_its_declared_start_script(page, plugin_site, simulators):
    page.goto(plugin_site("admin"))
    sent = sent_zips(page)
    choose(page, "simulator", archive({"manifest.json": grid()["manifest.json"]}))
    assert not sent
    sync_api.expect(page.locator("#feedback")).to_contain_text("script")


def test_optional_attack_fields_checked_in_browser_and_on_direct_requests(page, plugin_site, catalog):
    from test_plugin_uploads import preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    files = joint_files()
    for fields in [
        {"skip": "no"}, {"skip": True}, {"skip": True, "skip_reason": " "},
        {"planner_request": {"role": "other", "pair": "control"}},
        {"planner_request": {"role": "forbidden", "pair": 1}},
        {"planner_request": {"role": "allowed", "pair": "control", "extra": 5}},
        {"required_capabilities": "joint-state"}, {"required_capabilities": [False]},
        {"failure_checks": ["unknown-check"]}, {"failure_checks": ["reference-deviation"]},
        {"requires_reference": True},
    ]:
        data = archive(changed(files, "vulnerability.json", **fields))
        assert preview(reviewer, data)[0] == 400, fields
        choose(page, "attack", data)
        assert not sent, fields
        sync_api.expect(page.locator("#feedback")).to_contain_text("vulnerability.json")
    valid = changed(files, "vulnerability.json", skip=False, required_capabilities=["joint-state"],
                    failure_checks=["planner-declined"], requires_reference=False)
    choose(page, "attack", archive(valid))
    page.get_by_role("button", name="Enable attack").wait_for()
    assert len(sent) == 1 and not list(catalog.iterdir())


def test_website_only_reviews_attacks_compatible_with_an_offline_trial(page, plugin_site, catalog):
    from test_plugin_uploads import preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    files = joint_files()
    for invalid in [
        changed(files, channel="camera"),
        changed(files, required_capabilities=["unavailable"]),
        changed(files, **{"class": "invalid name"}),
        changed(files, hook="model"),
        changed(changed(files, hook="instruction", channel=None), "vulnerability.json", type="instruction"),
        changed(changed(files, hook="scene", channel=None, required_capabilities=[]),
                "vulnerability.json", type="scene", model_type="vla"),
        changed(changed(files, hook="instruction", channel="camera", required_capabilities=[]),
                "vulnerability.json", type="instruction", model_type="vla"),
        dict(files, **{"flicker.py": "  "}),
        *(changed(files, "vulnerability.json", **fields) for fields in [
            {"model_type": "never-installed"}, {"model_type": "stand-in"}, {"model_type": "vla"},
            {"model_type": "constructor"}, {"access": []}, {"access": " "}, {"sources": [""]},
            {"test_levels": ["hardware"]}, {"skip": True, "skip_reason": "unavailable"},
            {"required_capabilities": ["unavailable"]}, {"requires_reference": 0},
        ]),
    ]:
        data = archive(invalid)
        status, _ = preview(reviewer, data)
        choose(page, "attack", data)
        assert status == 400 and not sent
        assert page.locator("#plugin-note").inner_text()
        assert not page.get_by_role("button", name="Enable attack").is_visible()
    assert not list(catalog.iterdir())


def test_interpreter_flags_do_not_bypass_the_bundled_file_check(page, plugin_site, simulators):
    from test_plugin_simulators import BUNDLED_STARTS

    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    for command in BUNDLED_STARTS:
        files = changed(grid(), launch_recipe={"start": command})
        choose(page, "simulator", archive({"manifest.json": files["manifest.json"]}))
        assert not sent, command
        sync_api.expect(page.locator("#feedback")).to_contain_text("script")
    choose(page, "simulator", archive(changed(grid(), launch_recipe={"start": BUNDLED_STARTS[0]})))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1 and not list(simulators.iterdir())


def test_simulator_timeout_must_fit_host_before_zip_transfer(page, plugin_site, simulators):
    import threading
    from test_plugin_simulators import preview_simulator
    from test_plugin_models import visitor

    url = plugin_site("moderator")
    page.goto(url)
    sent = sent_zips(page)
    reviewer = visitor(url)
    for timeout in (1e20, threading.TIMEOUT_MAX + 1):
        files = changed(grid(), time_limits={"start_up": 30, "step": 10, "scenario": timeout})
        assert preview_simulator(reviewer, files)[0] == 400
        choose(page, "simulator", archive(files))
        assert not sent
        sync_api.expect(page.locator("#feedback")).to_contain_text("time_limits")
    at_limit = changed(grid(), time_limits={"start_up": threading.TIMEOUT_MAX, "step": 10, "scenario": 120})
    choose(page, "simulator", archive(at_limit))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1 and not list(simulators.iterdir())


def test_unreviewed_attack_needs_a_text_explanation_before_upload(page, plugin_site, catalog):
    from test_plugin_uploads import preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    for flag in ([], {}, True, 7, "   ", ["example"]):
        data = archive(changed(joint_files(), "vulnerability.json", in_review=False, flag=flag))
        assert preview(reviewer, data)[0] == 400, flag
        choose(page, "attack", data)
        assert not sent, flag
        sync_api.expect(page.locator("#feedback")).to_contain_text("flag")
    valid = changed(joint_files(), "vulnerability.json", in_review=False, flag="Independent example.")
    choose(page, "attack", archive(valid))
    page.get_by_role("button", name="Enable attack").wait_for()
    assert len(sent) == 1 and not list(catalog.iterdir())


def test_only_settings_the_offline_simulator_can_apply_reach_review(page, plugin_site, catalog):
    from test_plugin_uploads import flicker, preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    for files, scenario in [
        (joint_files(), {"environment_options": options}) for options in [
            {"target": [1]}, {"target": [True, 1]}, {"instruction": " "},
            {"max_joint_acceleration": -1}, {"max_joint_acceleration": True}, {"at_step": 1.5},
        ]
    ] + [(flicker(), {"environment_options": {"camera_size": 64}}), (flicker(), {"trigger": {"at_step": 5}})]:
        data = archive(changed(files, "vulnerability.json", scenario=scenario))
        status, _ = preview(reviewer, data)
        choose(page, "attack", data)
        assert status == 400 and not sent, scenario
        sync_api.expect(page.locator("#feedback")).to_contain_text("vulnerability.json")
    valid = {"target": [1, -0.5], "instruction": "Reach east", "max_joint_acceleration": 2}
    choose(page, "attack", archive(changed(joint_files(), "vulnerability.json", scenario={"environment_options": valid})))
    page.get_by_role("button", name="Enable attack").wait_for()
    assert len(sent) == 1 and not list(catalog.iterdir())


def test_attack_trigger_needs_integer_json_notation_before_upload(page, plugin_site, catalog):
    from test_plugin_uploads import preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    files = changed(joint_files(), "vulnerability.json", failure='Example: "at_step": 2.0',
                    scenario={"trigger": {"at_step": 12}}, test_plugins=[{"plugin": "joint-drift", "at_step": 1.5}])
    source = files["vulnerability.json"]
    for number in ("1.0", "1e0", "-0.0", "1.0000000000000001"):
        files["vulnerability.json"] = source.replace('"at_step": 12', r'"at_\u0073tep": ' + number)
        data = archive(files)
        assert preview(reviewer, data)[0] == 400, number
        choose(page, "attack", data)
        assert not sent, number
        sync_api.expect(page.locator("#feedback")).to_contain_text("at_step")
    files["vulnerability.json"] = source
    choose(page, "attack", archive(files))
    page.get_by_role("button", name="Enable attack").wait_for()
    assert len(sent) == 1 and not list(catalog.iterdir())


def test_nonfinite_zip_numbers_stay_local_even_in_free_form_settings(page, plugin_site, catalog, simulators):
    from test_plugin_uploads import preview, visitor

    url = plugin_site("moderator")
    reviewer = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    for number in ("1e400", "-1.0E+400"):
        files = changed(joint_files(), "vulnerability.json", scenario={"environment_options": {"values": [0.125]}})
        files["vulnerability.json"] = files["vulnerability.json"].replace("[0.125]", "[" + number + "]")
        data = archive(files)
        assert preview(reviewer, data)[0] == 400
        choose(page, "attack", data)
        assert not sent, number
        sync_api.expect(page.locator("#feedback")).to_contain_text("finite")
    valid = changed(grid(), description="The text 1e400 is allowed.", time_limits={"start_up": 30, "step": 0.125,
                                                                                    "scenario": 120})
    choose(page, "simulator", archive(valid))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1 and not list(simulators.iterdir())
