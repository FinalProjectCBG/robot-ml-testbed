"""Scene files are checked locally before transfer and chosen by label."""
from test_page_in_chrome import chrome, page, sync_api  # noqa: F401
from test_plugin_scenes import NORTH, WEST, bad_scenes, class_scene, worlds
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_plugin_uploads import archive, visitor
from test_plugin_zip_page import choose, sent_zips


def test_reject_bad_scene_files_before_transfer(page, plugin_site, simulators):
    page.goto(plugin_site("moderator"))
    sent = sent_zips(page)
    for scenes in bad_scenes():
        choose(page, "simulator", archive(worlds(scenes)))
        assert not sent, scenes
        sync_api.expect(page.locator("#feedback")).to_contain_text("scene")
    choose(page, "simulator", archive(class_scene()))
    assert not sent
    sync_api.expect(page.locator("#feedback")).to_contain_text("launch_recipe")
    files = {"grid/" + k: v for k, v in worlds([WEST, NORTH]).items()}
    choose(page, "simulator", archive(files))
    page.get_by_role("button", name="Enable simulator").wait_for()
    assert len(sent) == 1 and not list(simulators.iterdir())


def test_scene_label_case_folding_matches_direct_review(page, plugin_site, simulators):
    from test_plugin_simulators import preview_simulator

    url = plugin_site("moderator")
    admin = visitor(url)
    page.goto(url)
    sent = sent_zips(page)
    for first, second in [("ẞ", "SS"), ("Straße", "STRASSE"), ("ος", "οσ")]:
        files = worlds([dict(WEST, label=first), dict(NORTH, label=second)])
        assert preview_simulator(admin, files)[0] == 400
        choose(page, "simulator", archive(files))
        assert not sent, (first, second)
        sync_api.expect(page.locator("#feedback")).to_contain_text("unique")
    distinct = worlds([dict(WEST, label="I"), dict(NORTH, label="ı")])
    assert preview_simulator(admin, distinct)[0] == 200
    choose(page, "simulator", archive(distinct))
    assert len(sent) == 1
    page.get_by_role("button", name="Enable simulator").wait_for()


def test_maximum_scene_id_and_label_reach_review(page, plugin_site, simulators):
    from test_plugin_simulators import preview_simulator

    files = worlds([dict(WEST, id="w" * 64, label="🦾" * 100)])
    url = plugin_site("moderator")
    assert preview_simulator(visitor(url), files)[0] == 200
    page.goto(url)
    sent = sent_zips(page)
    choose(page, "simulator", archive(files))
    assert len(sent) == 1
    page.get_by_role("button", name="Enable simulator").wait_for()


def test_review_shows_the_named_scene_checksum_alongside_the_default(page, plugin_site, simulators):
    from plugin_page import select_model_file
    from test_plugin_models import POLICY, visitor
    from test_plugin_simulators import enable, preview_simulator

    admin = visitor(plugin_site("admin"))
    enable(admin, preview_simulator(admin, worlds([NORTH]))[1])
    page.goto(plugin_site())
    select_model_file(page, POLICY)
    page.get_by_label("Simulator", exact=True).select_option("grid-world")
    page.get_by_text("Add environments", exact=True).click()
    page.get_by_role("checkbox", name="North scene").check()
    page.get_by_role("button", name="Review test").click()
    review = page.locator("#test-review")
    review.wait_for()
    assert "Default settings" in review.inner_text()
    assert "North scene · Scene SHA-256 43f853bbb592" in review.inner_text()
    assert "worlds/north.txt" not in review.inner_text()
    page.get_by_role("button", name="Approve and run").click()
    results = page.locator("#test-results")
    results.get_by_role("link", name="Report").nth(1).wait_for()
    assert "North scene" in results.inner_text() and "Default" in results.inner_text()
