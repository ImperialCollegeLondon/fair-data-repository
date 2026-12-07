"""Tasks to be run by celery.

In particular, this includes tasks to be run periodically in the background.
"""

from io import BytesIO
from pathlib import Path
from typing import NotRequired, TypedDict

import requests
from celery import shared_task
from flask import current_app
from invenio_access.permissions import system_identity
from invenio_db import db
from invenio_rdm_records.proxies import (
    current_rdm_records_service,
    current_record_communities_service,
)

from .microsoft_graph_api_client import get_client
from .symplectic_interface import (
    MultipleAwardsFoundError,
    NoAwardsFoundError,
    NoUsersFoundError,
    SymplecticClient,
)
from .vocabs import (
    import_imperial_awards_from_symplectic,
    import_imperial_contributors_to_invenio,
    import_to_vocabulary,
)

# Define a mapping for relation_type to type_id more can be added as needed
relation_type_to_type_id = {
    "isderivedfrom": 1,
    "issupplementedby": 131,
}


@shared_task
def update_imperial_users() -> None:
    """Update the list of possible contributors from Imperial."""
    if not current_app.config["ICL_GRAPH_API_ENABLED"]:
        return

    client = get_client(
        current_app.config["ICL_MICROSOFT_TENANT_ID"],
        current_app.config["ICL_OAUTH_CLIENT_ID"],
        current_app.config["ICL_OAUTH_CLIENT_SECRET"],
    )
    import_imperial_contributors_to_invenio(client, current_app.logger)


@shared_task
def update_funders_vocabulary(archive_download_url: str) -> None:
    """Update the funder vocabulary from the ROR data dump."""
    # download the data zip archive
    response = requests.get(archive_download_url)
    response.raise_for_status()

    datastream_config = {
        "readers": [
            {
                "type": "zip",
                "args": {
                    "origin": BytesIO(response.content),
                    "regex": r"-ror-data\.json",
                },
            },
            # exploiting that yaml is a json superset use our streaming reader
            # helps avoid memory issues in deployment
            {"type": "stream-yaml"},
        ],
        "transformers": [{"type": "ror-funder"}],
        "writers": [
            {
                "type": "funders-service",
                "args": {"identity": system_identity, "update": True},
            }
        ],
    }
    import_to_vocabulary(datastream_config, allow_errors=False)


@shared_task
def export_record_to_symplectic(record, owner_username: str | None = None) -> None:
    """Syncronise record metadata to symplectic.

    If ``owner_username`` (an Imperial username) is provided, the owner of the record
    is also linked to the created Symplectic record.
    """
    if (
        not current_app.config["SYMPLECTIC_ENABLED"]
        or not current_app.config["SYMPLECTIC_RECORD_EXPORT_ENABLED"]
    ):
        return

    client = SymplecticClient(
        current_app.config["SYMPLECTIC_API_URL"],
        current_app.config["SYMPLECTIC_API_SUBSCRIPTION_KEY"],
        current_app.config["SYMPLECTIC_API_AUTH_HEADER"],
        current_app.config["SYMPLECTIC_MAX_RATE_LIMIT_RETRIES"],
    )
    object_id = client.create_record(record, current_app.config["DATACITE_PREFIX"])

    metadata = record.get("metadata", {})
    related_identifiers = metadata.get("related_identifiers", [])

    if current_app.config["SYMPLECTIC_PUBLICATION_LINKS_ENABLED"]:
        related_work_doi = {
            identifier["identifier"]: type_id
            for identifier in related_identifiers
            if identifier.get("scheme") == "doi"
            and (relation_type := identifier.get("relation_type", {})).get("id")
            and (type_id := relation_type_to_type_id.get(relation_type["id"]))
            is not None
        }

        for doi, type_id in related_work_doi.items():
            related_object_ids = client.fetch_related_objects(doi)
            for related_object_id in related_object_ids:
                client.link_related_records(
                    object_id, related_object_id, type_id, to_object_type="publication"
                )

    funding = metadata.get("funding", [])

    if current_app.config["SYMPLECTIC_FUNDING_LINKS_ENABLED"]:
        for fund in funding:
            award = fund.get("award", {})
            if award_id := award.get("id"):
                award_id_type = "institution-reference"
            elif award_id := award.get("number"):
                award_id_type = "funder-reference"

            if award_id:
                try:
                    related_award_id = client.get_related_awards(
                        award_id, award_id_type
                    )
                    client.link_related_records(
                        object_id, related_award_id, type_id=2, to_object_type="grant"
                    )
                except (NoAwardsFoundError, MultipleAwardsFoundError) as e:
                    current_app.logger.warning(f"Failed to link award {award_id}: {e}")
                    continue

    if current_app.config["SYMPLECTIC_USER_LINKS_ENABLED"] and owner_username:
        try:
            user_pid = client.get_user_proprietary_id(owner_username)
        except NoUsersFoundError as e:
            current_app.logger.warning(f"Failed to link record owner: {e}")
        else:
            client.link_user(
                object_id,
                user_pid,
                current_app.config["SYMPLECTIC_USER_RELATIONSHIP_TYPE"],
            )

    return


@shared_task
def import_full_affilations_vocab():
    """Import the full affiliations vocabulary from YAML file in app_data."""
    datastream_config = {
        "readers": [
            {
                "type": "stream-yaml",
                "args": {
                    "origin": Path(current_app.instance_path)
                    / "app_data"
                    / "vocabularies"
                    / "affiliations_ror_full.yaml",
                },
            },
        ],
        "transformers": [],
        "writers": [
            {
                "type": "affiliations-service",
                "args": {"identity": system_identity, "update": True},
            }
        ],
    }
    import_to_vocabulary(datastream_config, allow_errors=False)


@shared_task
def update_imperial_awards_from_symplectic() -> None:
    """Import awards from Symplectic into the awards vocabulary."""
    if not current_app.config.get("SYMPLECTIC_ENABLED", False):
        return
    import_imperial_awards_from_symplectic(current_app.logger)


class FileMetadata(TypedDict):
    """Metadata for a file to be downloaded and attached to a record."""

    filename: str
    url: str
    transfer: NotRequired[dict[str, object]]
    mimetype: str


@shared_task
def create_system_record_and_download_files(
    record: dict[str, object],
    files: list[FileMetadata],
    community: str = "",
    tombstone: bool = False,
) -> str:
    """Create a record owned by system_identity and download files from given URLs.

    This task is primarily intended to be used for the legacy repository migration
    but may be useful for other purposes.

    Args:
        record: The metadata for the record to be created.
        files: The files to download and attach to the record.
        community: If provided, record is added to the community with this ID.
        tombstone: If True, the record is immediately tombstoned after creation.
    """
    draft = current_rdm_records_service.create(system_identity, record)

    if draft.errors:
        raise ValueError(
            f"Metadata does not pass validation for draft {draft.id}: {draft.errors}"
        )

    draft_file_service = current_rdm_records_service.draft_files
    for f in files:
        file_data = [
            dict(
                key=f["filename"],
                transfer=f.get("transfer", {}),
                metadata=f.get("metadata", {}),
            )
        ]
        draft_file_service.init_files(system_identity, draft.id, file_data)

        with requests.get(f["url"], stream=True) as response:
            response.raise_for_status()
            # response.raw provides a buffered file like interface for streaming data
            # suitable for use with set_file_content
            draft_file_service.set_file_content(
                system_identity, draft.id, f["filename"], response.raw
            )
        draft_file_service.commit_file(system_identity, draft.id, f["filename"])

    # Unfortunately the service layer does not provide a way to provide the mimetype so
    # we have to peel the curtains back and set it directly in the database via the
    # object_version.
    draft_record_obj = current_rdm_records_service.draft_cls.pid.resolve(
        draft.id, registered_only=False
    )
    for f in files:
        object_version = draft_record_obj.files[f["filename"]].object_version
        object_version.mimetype = f["mimetype"]
        db.session.add(object_version)

    current_rdm_records_service.publish(system_identity, draft.id)

    if community:
        current_record_communities_service.add(
            system_identity,
            draft.id,
            data=dict(communities=[dict(id=community, require_review=False)]),
        )

    if tombstone:
        current_rdm_records_service.delete_record(
            system_identity, draft.id, dict(removal_reason=dict(id="retracted"))
        )

    return draft.id
