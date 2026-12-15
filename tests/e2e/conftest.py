"""Global test fixtures for end-to-end tests."""

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

import pytest
from flask_security.utils import hash_password
from ic_data_repo.permissions import deposit_action
from invenio_access.models import ActionUsers
from invenio_access.permissions import superuser_access, system_identity
from invenio_accounts.proxies import current_datastore
from invenio_app.factory import create_app as create_invenio_app
from invenio_communities.proxies import current_communities
from invenio_db import db
from invenio_pidstore.errors import PIDDoesNotExistError
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

pytest.base_url = "https://127.0.0.1:5000"

ARTIFACTS_DIR = Path("artifacts")
ARTIFACTS_DIR.mkdir(exist_ok=True)

DEPOSITOR_EMAIL = "test.user@test.co"
REVIEWER_EMAIL = "test.superuser@test.co"
TEST_PASSWORD = "password"
COMMUNITY_SLUG = "icl"


@pytest.fixture(scope="session", autouse=True)
def e2e_data():
    """Create the test users and the Imperial community, if they don't exist yet.

    Runs once per e2e session, in the database of the dev server under test.
    """
    app = create_invenio_app()
    with app.app_context():
        for email, action in (
            (DEPOSITOR_EMAIL, deposit_action),
            (REVIEWER_EMAIL, superuser_access),
        ):
            if current_datastore.find_user(email=email) is None:
                user = current_datastore.create_user(
                    email=email,
                    password=hash_password(TEST_PASSWORD),
                    active=True,
                    confirmed_at=datetime.now(UTC),
                )
                db.session.flush()
                db.session.add(ActionUsers.allow(action, user_id=user.id))
        db.session.commit()

        try:
            current_communities.service.read(system_identity, COMMUNITY_SLUG)
        except PIDDoesNotExistError:
            current_communities.service.create(
                system_identity,
                {
                    "slug": COMMUNITY_SLUG,
                    "metadata": {"title": "Imperial College London"},
                    "access": {"visibility": "public"},
                },
            )


def logout(driver):
    """Helper function to log out the current user."""
    driver.get(f"{pytest.base_url}/logout")
    WebDriverWait(driver, timeout=10).until(
        lambda d: (
            d.current_url == f"{pytest.base_url}/"
            and "user-profile-dropdown-btn" not in d.page_source
            and "Log in" in d.page_source
        )
    )


def login(driver, email, password, next_url="/"):
    """Helper function to log in a user."""
    logout(driver)

    login_query = urlencode({"next": next_url})
    driver.get(f"{pytest.base_url}/login/?{login_query}")
    WebDriverWait(driver, timeout=15).until(
        EC.visibility_of_element_located((By.ID, "email"))
    )
    driver.find_element(By.ID, "email").send_keys(email)
    driver.find_element(By.ID, "password").send_keys(password)
    driver.find_element(By.XPATH, "//button[normalize-space()='Log in']").click()


def open_submit_review_modal(driver):
    """Helper function to fill in a minimal upload and open the submit review modal.

    Returns the modal element.
    """
    login(driver, DEPOSITOR_EMAIL, TEST_PASSWORD, next_url="/uploads/new")

    WebDriverWait(driver, timeout=10).until(
        lambda d: d.current_url.endswith("uploads/new")
    )

    driver.find_element(By.ID, "metadata.title").send_keys("Test Submission")
    driver.find_element(By.ID, "metadata.description").send_keys(
        "This is a test submission."
    )

    driver.find_element(By.XPATH, "//button[normalize-space()='Add author']").click()
    WebDriverWait(driver, timeout=10).until(
        lambda d: d.find_element(By.ID, "person_or_org.family_name").is_displayed()
    )
    driver.find_element(By.ID, "person_or_org.family_name").send_keys("Test")
    driver.find_element(By.XPATH, "//button[normalize-space()='Save']").click()

    dummy_file_path = (Path(__file__).parent / "fixtures/dummy_file.txt").resolve()
    file_input = driver.find_element(By.CSS_SELECTOR, "input[type='file']")
    file_input.send_keys(str(dummy_file_path))

    submit_locator = (By.XPATH, "//button[normalize-space()='Submit for review']")
    submit_btn = WebDriverWait(driver, timeout=10).until(
        EC.element_to_be_clickable(submit_locator)
    )
    submit_btn.click()

    return WebDriverWait(driver, timeout=20).until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, ".ui.modal.active"))
    )


def tick_checkbox(driver, name):
    """Helper function to tick a Semantic UI checkbox by its input name."""
    checkbox = WebDriverWait(driver, 20).until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, f"input[type='checkbox'][name='{name}']")
        )
    )
    if not checkbox.is_selected():
        driver.execute_script("arguments[0].click();", checkbox)


def create_submission_and_get_request_url(driver):
    """Helper function to create a submission and return the request URL."""
    open_submit_review_modal(driver)

    required_checkbox_names = [
        "acceptAccessToRecord",
        "acceptAfterPublishRecord",
        "acceptDepositAgreement",
    ]
    for name in required_checkbox_names:
        tick_checkbox(driver, name)

    final_submit_btn = WebDriverWait(driver, timeout=10).until(
        EC.element_to_be_clickable(
            (By.XPATH, "//button[normalize-space()='Submit record for review']")
        )
    )
    final_submit_btn.click()

    driver.get_full_page_screenshot_as_file(
        str(ARTIFACTS_DIR / "submission_submitted.png")
    )

    WebDriverWait(driver, timeout=20).until(lambda d: "/requests" in d.current_url)
    return driver.current_url


def decline_submission(driver, request_url):
    """Helper function to decline a submission request as the reviewer.

    Returns the request's "Declined" status element once it is displayed.
    """
    login(driver, REVIEWER_EMAIL, TEST_PASSWORD, "/communities/icl/requests/")
    wait = WebDriverWait(driver, timeout=10)
    wait.until(lambda d: d.current_url.endswith("/communities/icl/requests/"))

    driver.get(request_url)
    wait.until(lambda d: d.current_url == request_url)

    decline_locator = (By.XPATH, "//button[normalize-space()='Decline']")
    wait.until(EC.element_to_be_clickable(decline_locator)).click()

    decline_modal = wait.until(EC.visibility_of_element_located((By.ID, "decline")))
    confirm_decline_btn = wait.until(
        lambda d: decline_modal.find_element(
            By.XPATH, ".//button[normalize-space()='Decline']"
        )
    )
    confirm_decline_btn.click()

    wait.until(lambda d: d.current_url == request_url)

    return wait.until(
        EC.visibility_of_element_located(
            (
                By.XPATH,
                "//h3[normalize-space()='Status']/following-sibling::div[1]"
                "//span[normalize-space()='Declined']",
            )
        )
    )


@pytest.fixture
def submission_request_url(driver):
    """Fixture to create a submission and return the request URL."""
    return create_submission_and_get_request_url(driver)


@pytest.fixture
def driver(request):
    """Selenium WebDriver fixture."""
    options = webdriver.FirefoxOptions()
    options.add_argument("--headless")
    _driver = webdriver.Firefox(options=options)
    _driver.get(pytest.base_url)

    body = _driver.find_element(By.TAG_NAME, "body")
    wait = WebDriverWait(_driver, timeout=10)
    wait.until(lambda _: body.is_displayed())

    yield _driver

    test_name = request.node.originalname
    screenshot_path = ARTIFACTS_DIR / f"{test_name}.png"
    _driver.get_full_page_screenshot_as_file(str(screenshot_path))

    _driver.quit()
