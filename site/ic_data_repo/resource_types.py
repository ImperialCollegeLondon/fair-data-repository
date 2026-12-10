"""Helper for record resource types."""


def is_collection(record):
    """Return whether a record has the collection resource type."""
    return (
        record is not None
        and record.get("metadata", {}).get("resource_type", {}).get("id")
        == "collection"
    )
