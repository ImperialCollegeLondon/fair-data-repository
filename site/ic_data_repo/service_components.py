"""Module for custom service components."""

from flask_principal import Identity
from invenio_access import Permission
from invenio_access.permissions import system_process
from invenio_accounts.models import User
from invenio_records_resources.services.errors import PermissionDeniedError
from invenio_records_resources.services.files.components import FileServiceComponent
from invenio_records_resources.services.records.components import ServiceComponent
from invenio_records_resources.services.uow import TaskOp
from invenio_vocabularies.proxies import current_service as vocabularies_service

from .description_transfer import DESCRIPTION_TRANSFER_TYPE
from .permissions import described_file_action
from .tasks import export_record_to_symplectic
from .utils import today_iso


class SymplecticComponent(ServiceComponent):
    """Service component handling synchronisation to Symplectic."""

    def publish(self, identity, draft=None, record=None):
        """Enqueue celery task to publish a record to Symplectic."""
        if (
            record
            and record.get("pids", {}).get("doi", {}).get("provider") == "datacite"
        ):
            # the owner rather than the publishing identity, which may be a curator
            owner = record.parent.access.owned_by
            user = owner.resolve() if owner else None
            # If the record is owned by the system identity then user will have a
            # special type. In that case we can't link to a user in Symplectic
            username = user.username if isinstance(user, User) else None
            self.uow.register(
                TaskOp(
                    export_record_to_symplectic,
                    record,
                    owner_username=username,
                )
            )


class DescribedFilePermissionComponent(FileServiceComponent):
    """Restrict mutating operations on described files."""

    @staticmethod
    def _require_permission(identity):
        if system_process in identity.provides:
            return

        if not Permission(described_file_action).allows(identity):
            raise PermissionDeniedError()

    def init_files(self, identity, id_, record, data):
        """Init files handler."""
        for file_metadata in data:
            transfer_type = file_metadata.get("transfer", {}).get("type")
            if transfer_type == DESCRIPTION_TRANSFER_TYPE:
                self._require_permission(identity)

    def set_file_content(self, identity, id_, file_key, stream, content_length, record):
        """Set file content handler."""
        transfer_type = record.files[file_key].transfer.transfer_type
        if transfer_type == DESCRIPTION_TRANSFER_TYPE:
            self._require_permission(identity)

    def commit_file(self, identity, id_, file_key, record):
        """Commit file handler."""
        transfer_type = record.files[file_key].transfer.transfer_type
        if transfer_type == DESCRIPTION_TRANSFER_TYPE:
            self._require_permission(identity)


class RestrictedLicensePermissionComponent(ServiceComponent):
    """Service component to enforce restricted license permissions."""

    def _enforce_restricted_license_permission(
        self, identity: Identity, data: dict[str, object] | None
    ):
        """Check if a restricted license is requested and test permission."""
        if not data:
            return

        # As the schema of data is not guaranteed when this component runs, we need to
        # strictly check the types of the fields we access to avoid runtime errors. If
        # it's not what we expect, just skip the permission check and let a following
        # service component handle the validation and raise an error.
        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            return
        deposit_licenses = metadata.get("rights")
        if not isinstance(deposit_licenses, list):
            return

        vocab_entries = vocabularies_service.read_many(
            identity, type="licenses", ids=[dl["id"] for dl in deposit_licenses]
        )

        if any("restricted" in entry["tags"] for entry in vocab_entries):
            self.service.require_permission(identity, "select_restricted_license")

    def create(self, identity, data=None, record=None, **kwargs):
        """Check if user has permission to create a record with a restricted license."""
        self._enforce_restricted_license_permission(identity, data)

    def update_draft(self, identity, data=None, record=None, **kwargs):
        """Check if user has permission to update a draft with a restricted license."""
        self._enforce_restricted_license_permission(identity, data)


class DomainMetadataPermissionComponent(ServiceComponent):
    """Enforces the domain-metadata action permission."""

    field = "imperial:domain_metadata"
    action_name = "edit_domain_metadata"

    def _field_present(self, data):
        return bool(data) and self.field in data.get("custom_fields", {})

    def _require_permission_if_present(self, identity, data):
        if not self._field_present(data):
            # this request's payload doesn't mention the field at all (e.g. a
            # depositor editing an unrelated field through the deposit form,
            # which never even sees this field) - nothing to gate.
            return

        self.service.require_permission(identity, self.action_name)

    def create(self, identity, data=None, record=None, **kwargs):
        """Gate imperial:domain_metadata on the initial draft creation."""
        self._require_permission_if_present(identity, data)

    def update_draft(self, identity, data=None, record=None, **kwargs):
        """Gate any add/update/reorder/remove to imperial:domain_metadata."""
        self._require_permission_if_present(identity, data)


class PublicationDatePermissionComponent(ServiceComponent):
    """Resolve the publication date of a draft.

    The schema leaves the field optional. On create and update_draft the incoming
    value is kept only if the identity may set it and supplied one; otherwise the
    stored value (or today's date) is used. On publish a missing date is set to
    today's date, as the upstream new_version strips it and publish-time validation
    discards loaded data.

    Must run before the default MetadataComponent, which copies the metadata
    onto the record, so that `record` still holds the previously stored value.
    """

    action_name = "set_publication_date"

    @staticmethod
    def _metadata(data):
        metadata = data.get("metadata") if data else None
        return metadata if isinstance(metadata, dict) else None

    def _resolve(self, identity, data, stored):
        metadata = self._metadata(data)
        if metadata is None:
            return
        if "publication_date" in metadata and self.service.check_permission(
            identity, self.action_name
        ):
            return
        metadata["publication_date"] = stored or today_iso()

    def create(self, identity, data=None, record=None, **kwargs):
        """Default the publication date to today unless the identity sets it."""
        self._resolve(identity, data, None)

    def update_draft(self, identity, data=None, record=None, **kwargs):
        """Retain the stored publication date unless the identity sets it."""
        stored = record.get("metadata", {}).get("publication_date")
        self._resolve(identity, data, stored)

    def publish(self, identity, draft=None, record=None, **kwargs):
        """Ensure the draft, and hence the record, has a publication date."""
        metadata = draft.get("metadata")
        if isinstance(metadata, dict) and not metadata.get("publication_date"):
            metadata["publication_date"] = today_iso()
