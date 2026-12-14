"""End-to-end tests for the ConditionalDeleteButton customisation.

The deposit form's delete card is overridden by ``ConditionalDeleteButton`` (see
``site/ic_data_repo/assets/semantic-ui/js/ic_data_repo/ConditionalDeleteButton.js``).
It always renders the upstream ``DeleteButton`` but, when the deposit's review has been
declined, it additionally shows a "Declined" status with an explanatory popup
suggesting that the deposit may be deleted.
"""

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import (
    DEPOSITOR_EMAIL,
    TEST_PASSWORD,
    decline_submission,
    login,
)

pytestmark = pytest.mark.e2e

DELETE_CARD_XPATH = (
    "//button[normalize-space()='Delete']"
    "/ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' card ')][1]"
)
DECLINED_POPUP_TEXT = "This deposit has been declined for inclusion and may be deleted."


def get_record_id(driver, request_url):
    """Look up the draft record ID that a submission request refers to."""
    request_id = request_url.rstrip("/").rsplit("/", 1)[-1]
    request = driver.execute_async_script(
        """
        const [requestId, done] = arguments;
        fetch(`/api/requests/${requestId}`)
            .then(response => response.json())
            .then(done);
        """,
        request_id,
    )
    return request["topic"]["record"]


def get_draft_status_code(driver, record_id):
    """Return the HTTP status code of the draft API endpoint for a record."""
    return driver.execute_async_script(
        """
        const [recordId, done] = arguments;
        fetch(`/api/records/${recordId}/draft`).then(response => done(response.status));
        """,
        record_id,
    )


def test_delete_button_without_declined_status(driver):
    """A saved draft shows the delete button but no declined status."""
    login(driver, DEPOSITOR_EMAIL, TEST_PASSWORD, next_url="/uploads/new")
    wait = WebDriverWait(driver, timeout=10)
    wait.until(lambda d: d.current_url.endswith("/uploads/new"))

    # The delete card is only rendered once a draft exists (upstream checks the
    # `can_delete_draft` permission), so save a draft first. Permissions are
    # passed to the form on page load, so reload the saved draft's page.
    driver.find_element(By.ID, "metadata.title").send_keys("Test draft")
    driver.find_element(By.XPATH, "//button[normalize-space()='Save draft']").click()
    wait.until(lambda d: "/uploads/new" not in d.current_url)
    driver.refresh()

    delete_card = wait.until(
        EC.visibility_of_element_located((By.XPATH, DELETE_CARD_XPATH))
    )

    # The upstream DeleteButton is still rendered inside the customised card...
    assert delete_card.find_element(
        By.XPATH, ".//button[normalize-space()='Delete']"
    ).is_displayed()
    # ...but the declined status is not shown for a deposit that is not declined.
    assert "Declined" not in delete_card.text
    assert delete_card.find_elements(By.CSS_SELECTOR, "i.info.circle.icon") == []


def test_declined_deposit_shows_status_and_can_be_deleted(
    driver, submission_request_url
):
    """A declined deposit shows its status, explains why, and can be deleted."""
    # The fixture leaves the depositor logged in on the request page.
    record_id = get_record_id(driver, submission_request_url)

    decline_submission(driver, submission_request_url)

    # Return to the deposit form as the depositor.
    deposit_url = f"{pytest.base_url}/uploads/{record_id}"
    login(driver, DEPOSITOR_EMAIL, TEST_PASSWORD, next_url=f"/uploads/{record_id}")
    wait = WebDriverWait(driver, timeout=10)
    wait.until(lambda d: d.current_url == deposit_url)

    delete_card = wait.until(
        EC.visibility_of_element_located((By.XPATH, DELETE_CARD_XPATH))
    )

    # The customised card shows the declined status...
    declined_label = delete_card.find_element(
        By.XPATH, ".//span[normalize-space()='Declined']"
    )
    assert declined_label.is_displayed()

    # ...with a popup explaining that the deposit may be deleted.
    info_icon = delete_card.find_element(By.CSS_SELECTOR, "i.info.circle.icon")
    ActionChains(driver).move_to_element(info_icon).perform()
    popup = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, ".ui.popup")))
    assert popup.text == DECLINED_POPUP_TEXT

    # The upstream delete button is still available and deletes the draft.
    wait.until(
        EC.element_to_be_clickable(
            delete_card.find_element(By.XPATH, ".//button[normalize-space()='Delete']")
        )
    ).click()
    confirm_modal = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, ".ui.modal.active"))
    )
    assert "Are you sure you want to delete this draft?" in confirm_modal.text
    confirm_modal.find_element(
        By.XPATH, ".//button[normalize-space()='Delete']"
    ).click()

    wait.until(lambda d: d.current_url != deposit_url)
    assert get_draft_status_code(driver, record_id) == 404
