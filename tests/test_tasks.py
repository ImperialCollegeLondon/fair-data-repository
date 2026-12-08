"""Tests for ic_data_repo.tasks."""

from io import BytesIO
from unittest.mock import patch

import pytest
from ic_data_repo.symplectic_interface import (
    MultipleUsersFoundError,
    NoUsersFoundError,
)
from ic_data_repo.tasks import (
    create_system_record_and_download_files,
    export_record_to_symplectic,
)
from invenio_access.permissions import system_identity
from invenio_rdm_records.proxies import current_rdm_records_service
from invenio_search.proxies import current_search


@pytest.fixture
def record_metadata():
    """Return metadata valid for publishing a dataset record."""
    return {
        "metadata": {
            "title": "System-created test dataset",
            "description": "A record created by a background task.",
            "resource_type": {"id": "dataset"},
            "publication_date": "2011-05-03",
            "creators": [
                {
                    "person_or_org": {
                        "type": "personal",
                        "given_name": "Test",
                        "family_name": "Creator",
                    }
                }
            ],
        },
        "files": {"enabled": True},
    }


@pytest.fixture(scope="module")
def app_config(app_config):
    """Disable the unrelated Symplectic publish integration."""
    app_config["SYMPLECTIC_ENABLED"] = False
    return app_config


def _get_created_record(include_deleted=False):
    """Read the sole record created by a test through the records service."""
    current_search.flush_and_refresh("*")
    results = current_rdm_records_service.search(
        system_identity, include_deleted=include_deleted
    )
    [record] = results.hits
    return current_rdm_records_service.read(
        system_identity, record["id"], include_deleted=include_deleted
    )


def test_create_system_record_publishes(
    location, record_metadata, search_clear, vocabularies
):
    """Test the task creates a published record through the RDM service."""
    record_metadata["files"]["enabled"] = False

    create_system_record_and_download_files(record_metadata, [])

    record = _get_created_record()

    assert record.data["metadata"]["title"] == record_metadata["metadata"]["title"]
    assert record.data["metadata"]["publication_date"] == "2011-05-03"


@pytest.mark.parametrize(
    "transfer_in,transfer_out",
    [
        ({}, {"type": "L"}),
        ({"transfer": {}}, {"type": "L"}),
        (
            {"transfer": {"type": "D", "description": "test_desc"}},
            {"type": "D", "description": "test_desc"},
        ),
    ],
)
@patch("ic_data_repo.tasks.requests")
def test_create_system_record_downloads_and_publishes_files(
    mock_requests,
    transfer_in,
    transfer_out,
    location,
    record_metadata,
    search_clear,
    vocabularies,
):
    """Test the task downloads, commits, and publishes supplied files."""
    file_content = b"column,value\nexample,42\n"
    file_name = "example.csv"
    file_url = "https://files.example.org/blah"
    file_mimetype = "text/testval"
    mock_requests.get().__enter__().raw = BytesIO(file_content)

    create_system_record_and_download_files(
        record_metadata,
        [
            {"filename": file_name, "url": file_url, "mimetype": file_mimetype}
            | transfer_in
        ],
    )

    record = _get_created_record()
    files = current_rdm_records_service.files.list_files(system_identity, record.id)
    downloaded_file = current_rdm_records_service.files.get_file_content(
        system_identity, record.id, file_name
    )

    assert [f["key"] for f in files.entries] == [file_name]
    assert [f["transfer"] for f in files.entries] == [transfer_out]
    assert [f["mimetype"] for f in files.entries] == [file_mimetype]
    with downloaded_file.open_stream("rb") as stream:
        assert stream.read() == file_content
    mock_requests.get.assert_called_with(file_url, stream=True)


def test_create_system_record_adds_to_community(
    location, record_metadata, search_clear, vocabularies
):
    """Test the task adds the created record to a specified community."""
    from invenio_communities.proxies import current_communities

    record_metadata["files"]["enabled"] = False

    community_slug = "test-community"
    current_communities.service.create(
        data=dict(
            slug=community_slug,
            metadata=dict(title="whatever"),
            access=dict(visibility="public"),
        ),
        identity=system_identity,
    )

    create_system_record_and_download_files(
        record_metadata, [], community=community_slug
    )

    record = _get_created_record()
    [record_community] = record.data["parent"]["communities"]["entries"]
    assert record_community["slug"] == community_slug


def test_create_system_record_tombstones(
    location, record_metadata, search_clear, vocabularies
):
    """Test the task tombstones the created record if requested."""
    record_metadata["files"]["enabled"] = False

    create_system_record_and_download_files(record_metadata, [], tombstone=True)

    record = _get_created_record(include_deleted=True)

    assert record.data["deletion_status"]["is_deleted"]
    assert record.data["tombstone"]["removal_reason"]["id"] == "retracted"


SYMPLECTIC_REC_ID = "123"
SYMPLECTIC_USER_PROPRIETARY_ID = "P123"


@pytest.fixture
def symplectic_client(app):
    """Enable Symplectic user links and mock out the Symplectic client."""
    for key in (
        "SYMPLECTIC_ENABLED",
        "SYMPLECTIC_RECORD_EXPORT_ENABLED",
        "SYMPLECTIC_USER_LINKS_ENABLED",
    ):
        app.config[key] = True
    with patch("ic_data_repo.tasks.SymplecticClient") as client_cls:
        client = client_cls.return_value
        client.create_record.return_value = SYMPLECTIC_REC_ID
        client.get_user_proprietary_id.return_value = SYMPLECTIC_USER_PROPRIETARY_ID
        yield client


def test_export_record_to_symplectic_links_owner(symplectic_client):
    """Test the record owner is linked to the created Symplectic record."""
    export_record_to_symplectic({"id": "recid-1234"}, owner_username="user123")

    symplectic_client.get_user_proprietary_id.assert_called_once_with("user123")
    symplectic_client.link_user.assert_called_once_with(
        SYMPLECTIC_REC_ID, SYMPLECTIC_USER_PROPRIETARY_ID, "publication-user-authorship"
    )


@pytest.mark.parametrize(
    "links_enabled,owner_username", [(False, "abc123"), (True, None)]
)
def test_export_record_to_symplectic_skips_owner_link(
    app, monkeypatch, symplectic_client, links_enabled, owner_username
):
    """Test the owner is not linked when disabled or no username is known."""
    monkeypatch.setitem(app.config, "SYMPLECTIC_USER_LINKS_ENABLED", links_enabled)

    export_record_to_symplectic({"id": "recid-1234"}, owner_username=owner_username)

    symplectic_client.get_user_proprietary_id.assert_not_called()
    symplectic_client.link_user.assert_not_called()


def test_export_record_to_symplectic_owner_not_found(symplectic_client, caplog):
    """Test a warning is logged if the owner is not found in Symplectic."""
    symplectic_client.get_user_proprietary_id.side_effect = NoUsersFoundError(
        "not found"
    )

    export_record_to_symplectic({"id": "recid-1234"}, owner_username="user123")

    symplectic_client.link_user.assert_not_called()
    assert "Failed to link record owner: not found" in caplog.text


def test_export_record_to_symplectic_multiple_owners_found(symplectic_client):
    """Test an error is raised if the owner username is ambiguous in Symplectic."""
    symplectic_client.get_user_proprietary_id.side_effect = MultipleUsersFoundError

    with pytest.raises(MultipleUsersFoundError):
        export_record_to_symplectic({"id": "recid-1234"}, owner_username="user123")

    symplectic_client.link_user.assert_not_called()
