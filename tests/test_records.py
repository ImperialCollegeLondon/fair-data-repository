"""Tests for records."""

from datetime import date
from unittest.mock import patch

import pytest
from invenio_access.permissions import system_identity
from invenio_oauth2server.models import Token
from invenio_oauth2server.proxies import current_oauth2server


def test_new_record_version(record_tester):
    """Test creating a new version of a record."""
    record_tester.create()
    record_tester.publish(identity=system_identity)

    # Create version 2 of the record.
    record_tester.new_version()
    record = record_tester.publish(identity=system_identity)
    assert record["metadata"]["publication_date"] == date.today().isoformat()


def test_publish_unmanaged_doi_not_exported_to_symplectic(record_tester):
    """Publishing a record with an unmanaged DOI does not register a Symplectic task."""
    # note the doi prefix should be different from the managed DOI prefix
    # set in conftest
    doi_data = {"identifier": "10.1111/external.1", "provider": "external"}
    record_tester.data["pids"] = {"doi": doi_data}
    record_tester.data["custom_fields"] = {"imperial:dart_id": "123456789"}
    draft = record_tester.create()
    assert draft["pids"]["doi"] == doi_data

    with patch("ic_data_repo.service_components.TaskOp") as task_op:
        record_tester.publish(identity=system_identity)

    task_op.assert_not_called()


@pytest.mark.parametrize(
    ("resource_type", "expect_parent_doi"),
    [
        ("collection", False),
        ("dataset", True),
    ],
)
def test_published_record_dois(record_tester, resource_type, expect_parent_doi):
    """Collections have one DOI; datasets also have a concept DOI."""
    record_tester.data["metadata"]["resource_type"] = {"id": resource_type}

    record_tester.create()
    record_tester.create_doi()
    record = record_tester.publish(identity=system_identity)

    assert record.data["pids"]["doi"]["identifier"]

    parent_doi = record.data["parent"].get("pids", {}).get("doi")

    if expect_parent_doi:
        assert parent_doi["identifier"]
        assert parent_doi["identifier"] != record.data["pids"]["doi"]["identifier"]
    else:
        assert parent_doi is None


@pytest.mark.parametrize(
    ("resource_type", "expected_status"),
    [
        ("collection", 403),
        ("dataset", 201),
    ],
)
def test_new_version_api(
    client,
    db,
    record_tester,
    user_depositor,
    resource_type,
    expected_status,
):
    """Only datasets can be versioned by their owner through the API."""
    record_tester.data["metadata"]["resource_type"] = {"id": resource_type}

    record_tester.create()
    record_tester.create_doi()
    record = record_tester.publish(identity=system_identity)

    scopes = [scope[0] for scope in current_oauth2server.scope_choices()]
    token = Token.create_personal(
        "version-test",
        user_depositor.id,
        scopes=scopes,
    )
    db.session.commit()

    response = client.post(
        f"/api/records/{record.id}/versions",
        headers={"Authorization": f"Bearer {token.access_token}"},
    )

    assert response.status_code == expected_status
