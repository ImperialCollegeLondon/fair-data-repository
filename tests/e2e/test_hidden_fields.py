"""End-to-end tests for the HiddenField customisation.

Several upload form fields are overridden by ``HiddenField`` (see
``site/ic_data_repo/assets/semantic-ui/js/ic_data_repo/HiddenField.js`` and
``assets/js/invenio_app_rdm/overridableRegistry/mapping.js``). Instead of the upstream
widget, each renders an ``<input type="hidden">`` inside a ``.hidden-form-input``
wrapper that is styled ``display: none``. Depositors never see these fields, but the
values set by ``APP_RDM_DEPOSIT_FORM_DEFAULTS`` are still kept in the form and saved
with the record.

The References accordion is hidden as a whole section, so it has no field path and no
named input to look for; for it we only check that the section is gone.
"""

import json
from datetime import date

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import DEPOSITOR_EMAIL, TEST_PASSWORD, login

pytestmark = pytest.mark.e2e

# Field path -> value expected from the deposit form defaults. A default of None
# means the field has no default and starts out empty.
HIDDEN_FIELDS = {
    "metadata.resource_type": "dataset",
    "metadata.publisher": "Imperial College London",
    "metadata.copyright": None,
}


def open_new_upload_form(driver):
    """Log in as the depositor and wait for the upload form to render."""
    login(driver, DEPOSITOR_EMAIL, TEST_PASSWORD, next_url="/uploads/new")
    wait = WebDriverWait(driver, timeout=10)
    wait.until(lambda d: d.current_url.endswith("/uploads/new"))
    wait.until(EC.visibility_of_element_located((By.ID, "metadata.title")))
    return wait


def visible(elements):
    """Return only the elements that are displayed."""
    return [element for element in elements if element.is_displayed()]


def test_hidden_fields_are_not_shown(driver):
    """The overridden fields are present only as hidden inputs, with no visible UI."""
    open_new_upload_form(driver)

    for field_path in HIDDEN_FIELDS:
        hidden_inputs = driver.find_elements(
            By.CSS_SELECTOR, f"input[type='hidden'][name='{field_path}']"
        )
        assert len(hidden_inputs) == 1, f"no hidden input for {field_path}"
        hidden_input = hidden_inputs[0]

        # The wrapper carries the class that the theme sets to `display: none`.
        hidden_input.find_element(
            By.XPATH,
            "./ancestor::div[contains(concat(' ', normalize-space(@class), ' '),"
            " ' hidden-form-input ')]",
        )
        assert not hidden_input.is_displayed()

        # None of the upstream widget is rendered: no visible input of another
        # type for the same field, and no visible label for it. Labels are matched
        # by field path, not text, because Related works rows have their own
        # "Resource type" label.
        assert (
            visible(
                driver.find_elements(
                    By.CSS_SELECTOR, f"[name='{field_path}']:not([type='hidden'])"
                )
            )
            == []
        ), f"{field_path} still has a visible input"
        assert (
            visible(driver.find_elements(By.CSS_SELECTOR, f"label[for='{field_path}']"))
            == []
        ), f"{field_path} still has a visible label"

    # The publication date is removed completely, not just hidden.
    assert driver.find_elements(By.ID, "metadata.publication_date") == []
    assert driver.find_elements(By.NAME, "metadata.publication_date") == []
    assert (
        driver.find_elements(By.CSS_SELECTOR, "label[for='metadata.publication_date']")
        == []
    )

    # The References section is replaced as a whole.
    assert driver.find_elements(By.ID, "references-section") == []
    assert (
        visible(driver.find_elements(By.CSS_SELECTOR, "[name^='metadata.references']"))
        == []
    )


def test_hidden_fields_keep_their_defaults(driver):
    """The hidden inputs hold the form defaults, and saving a draft stores them."""
    wait = open_new_upload_form(driver)

    def hidden_value(field_path):
        return driver.find_element(
            By.CSS_SELECTOR, f"input[type='hidden'][name='{field_path}']"
        ).get_attribute("value")

    for field_path, default in HIDDEN_FIELDS.items():
        if default is not None:
            assert hidden_value(field_path) == default, field_path

    # Save a draft and read it back from the API: the hidden values are submitted.
    driver.find_element(By.ID, "metadata.title").send_keys("Hidden fields test")
    driver.find_element(By.XPATH, "//button[normalize-space()='Save draft']").click()
    wait.until(lambda d: "/uploads/new" not in d.current_url)
    record_id = driver.current_url.rstrip("/").split("/")[-1].split("?")[0]

    draft = json.loads(
        driver.execute_async_script(
            """
            const [url, done] = arguments;
            fetch(url, {credentials: "same-origin"})
                .then((response) => response.text())
                .then(done);
            """,
            f"/api/records/{record_id}/draft",
        )
    )
    metadata = draft["metadata"]
    assert metadata["resource_type"]["id"] == "dataset"
    assert metadata["publisher"] == "Imperial College London"
    # Not from the form: the server sets the publication date of a new draft.
    assert metadata["publication_date"] == date.today().isoformat()
