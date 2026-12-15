"""End-to-end tests for the SubmitReviewModal customisation.

``SubmitReviewModalComponent`` (see
``assets/js/invenio_app_rdm/overridableRegistry/mapping.js``) parametrises the
upstream ``SubmitReviewModal`` with:

- an extra checkbox, ``acceptDepositAgreement``, which upstream makes mandatory like
  its own two checkboxes, and
- a line after the checkboxes linking to the data deposit agreement, whose URL comes
  from ``DATA_DEPOSIT_AGREEMENT_URL`` via a hidden input in the deposit page.
"""

import json

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import open_submit_review_modal, tick_checkbox

pytestmark = pytest.mark.e2e

AGREEMENT_CHECKBOX = "acceptDepositAgreement"
AGREEMENT_TEXT = (
    "This deposit meets the requirements of the Data Deposit Agreement. "
    "Please see the link below for more information."
)


def agreement_checkbox_field(modal):
    """Return the field wrapping the deposit agreement checkbox."""
    return modal.find_element(By.ID, f"{AGREEMENT_CHECKBOX}-checkbox")


def test_deposit_agreement_checkbox_and_link(driver):
    """The modal has the deposit agreement checkbox and links to the agreement."""
    modal = open_submit_review_modal(driver)

    checkbox_field = agreement_checkbox_field(modal)
    assert AGREEMENT_TEXT in checkbox_field.text
    assert not checkbox_field.find_element(
        By.CSS_SELECTOR, f"input[name='{AGREEMENT_CHECKBOX}']"
    ).is_selected()

    # The link points at the configured agreement, which the page passes to the
    # modal as a JSON-encoded hidden input.
    configured_url = json.loads(
        driver.find_element(
            By.CSS_SELECTOR, "input[name='data_deposit_agreement_url']"
        ).get_attribute("value")
    )
    assert configured_url

    link = modal.find_element(By.LINK_TEXT, "data deposit agreement")
    assert link.get_attribute("href") == configured_url
    assert link.get_attribute("target") == "_blank"
    assert "noopener" in link.get_attribute("rel").split()


def test_deposit_agreement_must_be_accepted(driver):
    """Submitting is blocked until the deposit agreement checkbox is ticked."""
    modal = open_submit_review_modal(driver)
    wait = WebDriverWait(driver, timeout=10)
    submit_locator = (
        By.XPATH,
        "//button[normalize-space()='Submit record for review']",
    )

    # Accept only the two upstream checkboxes.
    tick_checkbox(driver, "acceptAccessToRecord")
    tick_checkbox(driver, "acceptAfterPublishRecord")
    wait.until(EC.element_to_be_clickable(submit_locator)).click()

    wait.until(
        lambda _: "You must accept this." in agreement_checkbox_field(modal).text
    )
    assert modal.is_displayed()
    assert "/requests" not in driver.current_url

    tick_checkbox(driver, AGREEMENT_CHECKBOX)
    wait.until(EC.element_to_be_clickable(submit_locator)).click()

    WebDriverWait(driver, timeout=20).until(lambda d: "/requests" in d.current_url)
