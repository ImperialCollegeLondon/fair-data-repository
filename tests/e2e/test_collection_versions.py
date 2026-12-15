"""Browser tests for the collection new-version button."""

import pytest
from invenio_access.permissions import (
    any_user,
    authenticated_user,
    system_identity,
    system_process,
)
from invenio_access.utils import get_identity
from invenio_accounts.proxies import current_datastore
from invenio_app.factory import create_app
from invenio_communities.utils import load_community_needs
from invenio_rdm_records.proxies import current_rdm_records_service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import DEPOSITOR_EMAIL, TEST_PASSWORD, login

pytestmark = pytest.mark.e2e


@pytest.fixture
def published_record_id(resource_type):
    """Create a published test record owned by the E2E depositor."""
    app = create_app()

    with app.test_request_context(base_url=pytest.base_url):
        user = current_datastore.find_user(email=DEPOSITOR_EMAIL)
        assert user is not None, f"E2E depositor {DEPOSITOR_EMAIL} does not exist"

        identity = get_identity(user)
        identity.provides.update({any_user, authenticated_user, system_process})
        load_community_needs(identity)

        records = current_rdm_records_service
        draft = records.create(
            identity,
            {
                "metadata": {
                    "title": f"New version button test: {resource_type}",
                    "description": "A record for the new version button test.",
                    "resource_type": {"id": resource_type},
                    "creators": [
                        {
                            "person_or_org": {
                                "type": "personal",
                                "family_name": "Test",
                            }
                        }
                    ],
                },
                "files": {"enabled": False},
            },
        )

        published = False
        try:
            record = records.publish(system_identity, draft.id)
            published = True
            assert record.data["metadata"]["resource_type"]["id"] == resource_type
            yield record.id
        finally:
            if published:
                records.delete_record(
                    system_identity,
                    draft.id,
                    {
                        "is_visible": False,
                        "citation_text": "E2E test record",
                    },
                )
            else:
                records.delete_draft(system_identity, draft.id)


@pytest.mark.parametrize(
    ("resource_type", "expect_button"),
    [
        ("collection", False),
        ("dataset", True),
    ],
)
def test_new_version_button(driver, published_record_id, resource_type, expect_button):
    """Show the new-version button for datasets but not collections."""
    driver.set_window_size(1400, 900)

    login(
        driver,
        DEPOSITOR_EMAIL,
        TEST_PASSWORD,
        next_url=f"/records/{published_record_id}",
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
