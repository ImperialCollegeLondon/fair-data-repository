"""Tests for records."""

from datetime import date
from unittest.mock import patch

from invenio_access.permissions import system_identity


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
