"""Permission configuration."""

from typing import ClassVar

from flask_principal import ActionNeed
from invenio_rdm_records.services.generators import IfNewRecord
from invenio_rdm_records.services.permissions import RDMRecordPermissionPolicy
from invenio_records_permissions.generators import (
    ConditionalGenerator,
    Disable,
    Generator,
    IfConfig,
    SystemProcess,
)
from invenio_records_resources.services.files.generators import IfTransferType

from .description_transfer import DESCRIPTION_TRANSFER_TYPE
from .resource_types import is_collection

ALLOWED_JOB_FAMILIES = [
    "Academic & Research",
    "Honorary Academics",
    "Clinical Research",
    "Clinical Academic",
    "Visiting Researcher",
]
"""The job families that are allowed to deposit datasets."""

POSTGRADUATE_ROLE_TYPE = "Research Postgraduate"
"""The role types that are allowed to deposit datasets."""


deposit_action = ActionNeed("deposit-action")
"""Action representing the ability to deposit datasets."""

restricted_license_action = ActionNeed("restricted-license-action")
"""Action representing the ability to select a restricted licence."""

described_file_action = ActionNeed("described-file-action")
"""Action representing the ability to upload files with descriptions."""

domain_metadata_action = ActionNeed("domain-metadata-action")
"""Action representing the ability to add, update, reorder, or remove
imperial:domain_metadata entries."""

set_publication_date_action = ActionNeed("set-publication-date-action")
"""Action representing the ability to set an explicit publication date."""


class AbleToDeposit(Generator):
    """Permission generator for dataset deposit."""

    def needs(self, **kwargs):
        """The needs associated with the dataset deposit permission."""
        return [deposit_action]


class AbleToSelectRestrictedLicense(Generator):
    """Permission generator for selecting a restricted licence."""

    def needs(self, **kwargs):
        """The needs associated with restricted licence selection."""
        return [restricted_license_action]


class AbleToEditDomainMetadata(Generator):
    """Permission generator for editing domain metadata."""

    def needs(self, **kwargs):
        """The needs associated with the domain metadata permission."""
        return [domain_metadata_action]


class AbleToSetPublicationDate(Generator):
    """Permission generator for setting the publication date."""

    def needs(self, **kwargs):
        """The needs associated with the publication date permission."""
        return [set_publication_date_action]


class IfCollection(ConditionalGenerator):
    """Select permissions according to whether the record is a collection."""

    def _condition(self, record=None, **kwargs):
        return is_collection(record)


class ImperialRecordPermissionPolicy(RDMRecordPermissionPolicy):
    """The permission policy for the repository.

    A customised version of the standard InvenioRDM permission policy.
    Implements additional restrictions on depositing datasets.
    """

    can_create: ClassVar = [AbleToDeposit(), SystemProcess()]

    can_new_version: ClassVar = [
        IfCollection(
            then_=[Disable()],
            else_=RDMRecordPermissionPolicy.can_new_version,
        )
    ]

    can_select_restricted_license: ClassVar = [
        AbleToSelectRestrictedLicense(),
        SystemProcess(),
    ]
    can_edit_domain_metadata: ClassVar = [AbleToEditDomainMetadata(), SystemProcess()]
    can_set_publication_date: ClassVar = [AbleToSetPublicationDate(), SystemProcess()]

    # Described file permissions.
    can_draft_create_files: ClassVar = [
        *RDMRecordPermissionPolicy.can_draft_create_files,
        IfTransferType(
            DESCRIPTION_TRANSFER_TYPE,
            RDMRecordPermissionPolicy.can_review,
        ),
    ]
    can_draft_set_content_files: ClassVar = [
        *RDMRecordPermissionPolicy.can_draft_set_content_files,
        IfTransferType(
            DESCRIPTION_TRANSFER_TYPE,
            RDMRecordPermissionPolicy.can_review,
        ),
    ]
    can_draft_commit_files: ClassVar = [
        *RDMRecordPermissionPolicy.can_draft_commit_files,
        IfTransferType(
            DESCRIPTION_TRANSFER_TYPE,
            RDMRecordPermissionPolicy.can_review,
        ),
    ]
    can_draft_get_content_files: ClassVar = [
        *RDMRecordPermissionPolicy.can_draft_get_content_files,
        IfTransferType(
            DESCRIPTION_TRANSFER_TYPE,
            RDMRecordPermissionPolicy.can_draft_read_files,
        ),
    ]
    can_get_content_files: ClassVar = [
        *RDMRecordPermissionPolicy.can_get_content_files,
        IfTransferType(
            DESCRIPTION_TRANSFER_TYPE,
            RDMRecordPermissionPolicy.can_read_files,
        ),
    ]

    # override to allow SystemProcess to manage files
    can_manage_files: ClassVar = (
        IfConfig(
            "RDM_ALLOW_METADATA_ONLY_RECORDS",
            then_=[
                IfNewRecord(
                    then_=RDMRecordPermissionPolicy.can_authenticated,
                    else_=RDMRecordPermissionPolicy.can_review,
                )
            ],
            else_=[SystemProcess()],
        ),
    )


def user_is_postgraduate(role_type: str, job_family: str | None) -> bool:
    """Checks if a user is a postgraduate."""
    if role_type == POSTGRADUATE_ROLE_TYPE:
        return True
    return False


def user_is_allowed_employee(role_type: str, job_family: str | None) -> bool:
    """Checks if a user has an allowed job family."""
    if job_family in ALLOWED_JOB_FAMILIES:
        if role_type == POSTGRADUATE_ROLE_TYPE:
            raise ValueError("Unexpected combination of role type and job family.")
        return True
    return False


def can_user_deposit(role_type: str, job_family: str | None) -> bool:
    """Checks if a user can deposit datasets based on their identity data."""
    if user_is_postgraduate(role_type, job_family) or user_is_allowed_employee(
        role_type, job_family
    ):
        return True
    return False
