"""Browser tests for the collection new-version button."""

import os

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import DEPOSITOR_EMAIL, TEST_PASSWORD, login

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(
    ("environment_variable", "expect_button"),
    [
        ("HELIX_TEST_COLLECTION_ID", False),
        ("HELIX_TEST_DATASET_ID", True),
    ],
)
def test_new_version_button(driver, environment_variable, expect_button):
    """Show the new-version button for datasets but not collections."""
    record_id = os.environ[environment_variable]
    driver.set_window_size(1400, 900)

    login(
        driver,
        DEPOSITOR_EMAIL,
        TEST_PASSWORD,
        next_url=f"/records/{record_id}",
    )

    wait = WebDriverWait(driver, timeout=20)
    wait.until(
        lambda browser: browser.find_elements(
            By.CSS_SELECTOR,
            "#recordManagement .record-management",
        )
    )

    buttons = driver.find_elements(
        By.XPATH,
        "//*[@id='recordManagement']//button[normalize-space()='New version']",
    )

    if expect_button:
        assert len(buttons) == 1
        assert buttons[0].is_displayed()
        assert buttons[0].is_enabled()
    else:
        assert buttons == []
