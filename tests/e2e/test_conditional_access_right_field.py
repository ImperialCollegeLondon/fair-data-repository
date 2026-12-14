"""End-to-end tests for ConditionalAccessRightFieldComponent."""

import json
from io import BytesIO

import pytest
from invenio_access.permissions import any_user, authenticated_user, system_identity
from invenio_access.utils import get_identity
from invenio_accounts.proxies import current_datastore
from invenio_app.factory import create_app
from invenio_communities.proxies import current_communities
from invenio_communities.utils import load_community_needs
from invenio_rdm_records.proxies import current_rdm_records_service
from invenio_requests.proxies import current_requests_service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from tests.e2e.conftest import DEPOSITOR_EMAIL, TEST_PASSWORD, login

pytestmark = pytest.mark.e2e


@pytest.fixture
def submitted_draft():
    """Create a reviewable draft in the running application's backend."""
    app = create_app()
    with app.test_request_context(base_url=pytest.base_url):
        user = current_datastore.find_user(email=DEPOSITOR_EMAIL)
        assert user is not None
        identity = get_identity(user)
        identity.provides.update({any_user, authenticated_user})
        load_community_needs(identity)
        community = current_communities.service.read(system_identity, "icl")
        records = current_rdm_records_service

        draft = records.create(
            identity,
            {
                "metadata": {
                    "title": "Conditional access field test",
                    "description": "A test submission.",
                    "resource_type": {"id": "dataset"},
                    "publication_date": "2024-01-01",
                    "publisher": "Imperial College London",
                    "creators": [
                        {"person_or_org": {"type": "personal", "family_name": "Test"}}
                    ],
                },
                "files": {"enabled": True},
            },
        )
        request_id = None
        submitted = False
        try:
            records.draft_files.init_files(identity, draft.id, [{"key": "test.txt"}])
            records.draft_files.set_file_content(
                identity, draft.id, "test.txt", BytesIO(b"Test content")
            )
            records.draft_files.commit_file(identity, draft.id, "test.txt")
            request = records.review.create(
                identity,
                {
                    "type": "community-submission",
                    "receiver": {"community": community.id},
                },
                record=draft._record,
            )
            request_id = request.id
            records.review.submit(identity, draft.id, require_review=True)
            submitted = True
            yield app, draft.id, request_id
        finally:
            # Clean up
            if submitted:
                request = current_requests_service.read(system_identity, request_id)
                if request.data["status"] == "submitted":
                    current_requests_service.execute_action(
                        system_identity, request_id, "cancel"
                    )
            records.delete_draft(system_identity, draft.id)


def test_visibility_field_hidden_after_decline(driver, submitted_draft):
    """The submitter sees visibility before, but not after, a decline."""
    app, draft_id, request_id = submitted_draft
    edit_path = f"/uploads/{draft_id}"
    login(driver, DEPOSITOR_EMAIL, TEST_PASSWORD, next_url=edit_path)
    wait = WebDriverWait(driver, 20)
    visibility_field = (By.CSS_SELECTOR, ".access-right")
    wait.until(EC.visibility_of_element_located(visibility_field))

    with app.test_request_context(base_url=pytest.base_url):
        current_requests_service.execute_action(system_identity, request_id, "decline")

    driver.get(f"{pytest.base_url}{edit_path}")
    wait.until(
        lambda d: (
            json.loads(d.find_element(By.ID, "deposits-record").get_property("value"))[
                "status"
            ]
            == "declined"
        )
    )
    wait.until(EC.visibility_of_element_located((By.ID, "metadata.title")))
    assert not driver.find_elements(*visibility_field)
