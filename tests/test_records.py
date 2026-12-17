"""Tests for records."""

from datetime import date
from unittest.mock import patch

import pytest
from invenio_access.permissions import system_identity
from invenio_rdm_records.proxies import current_rdm_records_service as records_service
from invenio_records_resources.services.errors import PermissionDeniedError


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


def test_collection_cannot_have_new_version(record_tester):
    """The owner cannot create a new version of a collection."""
    record_tester.data["metadata"]["resource_type"] = {"id": "collection"}

    record_tester.create()
    record_tester.create_doi()
    record_tester.publish(identity=system_identity)

    with pytest.raises(PermissionDeniedError):
        record_tester.new_version()


def test_collection_can_be_edited_without_changing_doi(record_tester, user_depositor):
    """Editing a collection retains its record DOI and does not create a concept DOI."""
    record_tester.data["metadata"]["resource_type"] = {"id": "collection"}

    record_tester.create()
    record_tester.create_doi()
    original = record_tester.publish(identity=system_identity)

    original_id = original.id
    original_doi = original.data["pids"]["doi"]["identifier"]

    records_service.edit(user_depositor.identity, original_id)

    record_tester.data["metadata"]["title"] = "Updated collection"
    record_tester.update_draft()

    updated = record_tester.publish(identity=system_identity)

    assert updated.id == original_id
    assert updated.data["metadata"]["title"] == "Updated collection"
    assert updated.data["pids"]["doi"]["identifier"] == original_doi
    assert updated.data["parent"].get("pids", {}).get("doi") is None


def test_dataset_new_version_keeps_concept_doi(record_tester):
    """A new dataset version retains the concept DOI."""
    record_tester.create()
    record_tester.create_doi()
    first = record_tester.publish(identity=system_identity)

    first_id = first.id
    first_record_doi = first.data["pids"]["doi"]["identifier"]
    first_parent_doi = first.data["parent"]["pids"]["doi"]["identifier"]

    record_tester.new_version()
    record_tester.create_doi()
    second = record_tester.publish(identity=system_identity)

    assert second.id != first_id
    assert second.data["pids"]["doi"]["identifier"] != first_record_doi
    assert second.data["parent"]["pids"]["doi"]["identifier"] == first_parent_doi
