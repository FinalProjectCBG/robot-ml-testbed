"""File inputs can receive files before the website is ready to handle them."""
from test_page_in_chrome import sync_api


def select_file(page, label, file):
    control = page.get_by_label(label)
    sync_api.expect(control).to_be_visible()
    sync_api.expect(control).to_be_enabled()
    control.set_input_files(file)


def select_model_file(page, path):
    select_file(page, "Upload model", path)
    model = page.get_by_label("Model", exact=True)
    sync_api.expect(model.locator("option:checked")).to_contain_text(path.name)
    assert model.input_value()
