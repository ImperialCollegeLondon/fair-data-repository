"""Symplectic API client for creating records in Symplectic Elements."""

import time
from datetime import datetime
from functools import partial

import requests
from lxml import etree

NAMESPACE_URI = "http://www.symplectic.co.uk/publications/api"
etree.register_namespace("api", NAMESPACE_URI)
SYMPLECTIC_DATASET_TYPE_ID = "22"


class SymplecticException(Exception):
    """Base exception for Symplectic API errors."""


class NoAwardsFoundError(SymplecticException):
    """Raised when no awards are found for a given search criteria."""


class MultipleAwardsFoundError(SymplecticException):
    """Raised when multiple awards are found."""


class NoUsersFoundError(SymplecticException):
    """Raised when no users are found for a given username."""


class MultipleUsersFoundError(SymplecticException):
    """Raised when multiple users are found for a given username."""


class SymplecticClient:
    """Client for interacting with the Symplectic API."""

    NAMESPACE_URI = NAMESPACE_URI
    api_qname = staticmethod(partial(etree.QName, NAMESPACE_URI))

    def __init__(self, api_url, api_key, auth_header_name, max_rate_limit_retries):
        """Initialize the Symplectic client."""
        if max_rate_limit_retries < 0:
            raise ValueError("max_rate_limit_retries must be non-negative")
        self.api_url = api_url
        self.api_key = api_key
        self.auth_header_name = auth_header_name
        self.max_rate_limit_retries = max_rate_limit_retries
        self.headers = {
            "Content-Type": "text/xml",
            self.auth_header_name: self.api_key,
            # set custom User-Agent as in deployment the azure web application
            # firewall covering the Symplectic APIM doesn't like the requests one
            "User-Agent": "Helix",
        }

    def _request(self, method, url, **kwargs):
        """Send a request, retrying rate-limited responses as directed."""
        with requests.Session() as session:
            request = requests.Request(method, url, headers=self.headers, **kwargs)
            prepared = session.prepare_request(request)
            settings = session.merge_environment_settings(
                prepared.url, {}, None, None, None
            )
            for attempt in range(self.max_rate_limit_retries + 1):
                response = session.send(prepared, **settings)
                if (
                    response.status_code != 429
                    or attempt == self.max_rate_limit_retries
                ):
                    break

                try:
                    delay = int(response.headers["Retry-After"])
                except (KeyError, ValueError) as exc:
                    raise requests.exceptions.HTTPError(
                        "HTTP 429 response has a missing or invalid Retry-After header",
                        response=response,
                    ) from exc
                response.close()
                time.sleep(delay)

        response.raise_for_status()
        return response

    def add_doi_subtree(self, parent_element, doi_type, doi):
        """Add a DOI subtree to the XML tree."""
        doi_element = etree.SubElement(
            parent_element,
            self.api_qname("field"),
            attrib={
                "name": doi_type,
                "type": "text",
                "display-name": doi_type,
            },
        )
        doi_text_element = etree.SubElement(
            doi_element,
            self.api_qname("text"),
        )
        doi_text_element.text = doi

        links_element = etree.SubElement(doi_element, self.api_qname("links"))
        etree.SubElement(
            links_element,
            self.api_qname("link"),
            attrib={
                "type": "doi",
                "href": f"https://doi.org/{doi}",
            },
        )
        etree.SubElement(
            links_element,
            self.api_qname("link"),
            attrib={
                "type": "altmetric",
                "href": f"https://www.altmetric.com/details.php?doi={doi}",
            },
        )

    def generate_record_xml(self, record, datacite_prefix):
        """Generate the XML for the record to be created in Symplectic."""
        metadata = record.get("metadata", {})

        import_record_element = etree.Element(
            self.api_qname("import-record"),
            attrib={
                "type-name": "dataset",
                "type-id": SYMPLECTIC_DATASET_TYPE_ID,
            },
            nsmap={"api": self.NAMESPACE_URI},
        )
        native_element = etree.SubElement(
            import_record_element,
            self.api_qname("native"),
        )

        title_element = etree.SubElement(
            native_element,
            self.api_qname("field"),
            attrib={
                "name": "title",
                "type": "text",
                "display-name": "Title",
            },
        )
        title_text_element = etree.SubElement(
            title_element,
            self.api_qname("text"),
        )
        title_text_element.text = metadata.get("title")

        if description := metadata.get("description"):
            abstract_element = etree.SubElement(
                native_element,
                self.api_qname("field"),
                attrib={
                    "name": "abstract",
                    "type": "text",
                    "display-name": "Abstract",
                },
            )
            abstract_text_element = etree.SubElement(
                abstract_element,
                self.api_qname("text"),
            )
            abstract_text_element.text = description

        authors_element = etree.SubElement(
            native_element,
            self.api_qname("field"),
            attrib={
                "name": "authors",
                "type": "person-list",
                "display-name": "Authors/Contributors",
            },
        )
        people_element = etree.SubElement(authors_element, self.api_qname("people"))
        for creator in metadata.get("creators", []):
            po = creator.get("person_or_org", {})
            person_element = etree.SubElement(people_element, self.api_qname("person"))
            last_name_element = etree.SubElement(
                person_element, self.api_qname("last-name")
            )
            last_name_element.text = po.get("family_name")
            first_names_element = etree.SubElement(
                person_element, self.api_qname("first-names")
            )
            first_names_element.text = po.get("given_name")
            # Add ORCID if present
            for identifier in po.get("identifiers", []):
                if identifier.get("scheme") == "orcid":
                    identifiers_element = etree.SubElement(
                        person_element, self.api_qname("identifiers")
                    )
                    orcid_element = etree.SubElement(
                        identifiers_element,
                        self.api_qname("identifier"),
                        attrib=dict(scheme="orcid"),
                    )
                    orcid_element.text = identifier.get("identifier")

        # Licence/Rights
        rights = metadata.get("rights", [])
        if rights:
            licence_element = etree.SubElement(
                native_element,
                self.api_qname("field"),
                attrib={
                    "name": "c-licence",
                    "type": "text",
                    "display-name": "Licence",
                },
            )
            licence_text_element = etree.SubElement(
                licence_element, self.api_qname("text")
            )
            licence_text_element.text = rights[0].get("id")

        # Add c-validated-doi field if a DOI is present
        doi = f"{datacite_prefix}/{record.get('id')}"

        self.add_doi_subtree(native_element, "c-validated-doi", doi)

        # Add c-related-doi fields for each DOI in related_identifiers
        for identifier in metadata.get("related_identifiers", []):
            relation_type = identifier.get("relation_type", {})
            if (
                relation_type.get("id") == "ispublishedin"
                and identifier.get("scheme") == "doi"
            ):
                related_doi_element = etree.SubElement(
                    native_element,
                    self.api_qname("field"),
                    attrib={
                        "name": "c-related-doi",
                        "type": "text",
                        "display-name": "DOI of related publication",
                    },
                )
                related_doi_text = etree.SubElement(
                    related_doi_element, self.api_qname("text")
                )
                related_doi_text.text = identifier.get("identifier")

        version = metadata.get("version")
        if version:
            version_element = etree.SubElement(
                native_element,
                self.api_qname("field"),
                attrib={
                    "name": "version",
                    "type": "text",
                    "display-name": "Version",
                },
            )
            version_text_element = etree.SubElement(
                version_element, self.api_qname("text")
            )
            version_text_element.text = str(version)

        pub_date = metadata["publication_date"]  # Will raise KeyError if missing
        pub_date_obj = datetime.fromisoformat(pub_date)
        publication_date_element = etree.SubElement(
            native_element,
            self.api_qname("field"),
            attrib={
                "name": "publication-date",
                "type": "date",
                "display-name": "Publication Date",
            },
        )
        publication_date_date_element = etree.SubElement(
            publication_date_element, self.api_qname("date")
        )
        publication_day_element = etree.SubElement(
            publication_date_date_element, self.api_qname("day")
        )
        publication_day_element.text = str(pub_date_obj.day)
        publication_month_element = etree.SubElement(
            publication_date_date_element, self.api_qname("month")
        )
        publication_month_element.text = str(pub_date_obj.month)
        publication_year_element = etree.SubElement(
            publication_date_date_element, self.api_qname("year")
        )
        publication_year_element.text = str(pub_date_obj.year)

        return import_record_element

    def create_record(self, metadata, datacite_prefix):
        """Create a record in Symplectic Elements."""
        record_xml = self.generate_record_xml(metadata, datacite_prefix)

        proprietary_id = metadata.get("id")
        url = f"{self.api_url}/publication/records/manual/{proprietary_id}"
        response = self._request(
            "put", url, data=etree.tostring(record_xml, encoding="unicode")
        )

        root = etree.fromstring(response.content)
        ns = {"api": NAMESPACE_URI}

        object_elem = root.find(".//api:object", namespaces=ns)
        object_id = object_elem.get("id") if object_elem is not None else None

        return object_id

    def fetch_related_objects(self, related_doi_text):
        """Search for all object_ids to link to based on related DOI."""
        url = (
            f"{self.api_url}/publications?detail=single-record&"
            f'query=doi="{related_doi_text}"'
        )
        response = self._request("get", url)

        root = etree.fromstring(response.content)
        ns = {"api": NAMESPACE_URI}

        # Find all object elements and extract their IDs
        object_elems = root.findall(".//api:object", namespaces=ns)
        related_object_ids = [
            elem.get("id") for elem in object_elems if elem is not None
        ]

        return related_object_ids

    def _import_relationship(self, from_object, to_object, type_tag, type_value):
        """Create a relationship between two objects identified in Elements."""
        root = etree.Element("import-relationship", xmlns=NAMESPACE_URI)
        etree.SubElement(root, "from-object").text = from_object
        etree.SubElement(root, "to-object").text = to_object
        etree.SubElement(root, type_tag).text = f"{type_value}"

        xml_data = etree.tostring(root, encoding="unicode", pretty_print=True)

        url = f"{self.api_url}/relationships"
        return self._request("post", url, data=xml_data)

    def link_related_records(
        self, from_object_id, to_object_id, type_id, to_object_type
    ):
        """Link related records using the object IDs from the responses from the API."""
        return self._import_relationship(
            f"publication({from_object_id})",
            f"{to_object_type}({to_object_id})",
            "type-id",
            type_id,
        )

    def get_user_proprietary_id(self, username):
        """Get the proprietary ID of the user with the given username."""
        response = self._request("get", f"{self.api_url}/user-feed/users/{username}")
        root = etree.fromstring(response.content)
        ns = {"api": NAMESPACE_URI}

        proprietary_ids = [
            elem.text
            for elem in root.findall(
                ".//api:user-feed-entry/api:proprietary-id", namespaces=ns
            )
        ]

        if not proprietary_ids:
            raise NoUsersFoundError(f"No users found with username '{username}'")
        if len(proprietary_ids) > 1:
            raise MultipleUsersFoundError(
                f"Multiple users found with username '{username}': {proprietary_ids}"
            )

        return proprietary_ids[0]

    def link_user(self, object_id, user_proprietary_id, type_name):
        """Create a relationship between a publication and a user."""
        return self._import_relationship(
            f"publication({object_id})",
            f"user(pid-{user_proprietary_id})",
            "type-name",
            type_name,
        )

    def get_related_awards(self, award_id, award_type_id):
        """This calls the symplectic API to get the related awards."""
        url = (
            f"{self.api_url}/grants?detail=full&per-page=25&page=15&query="
            f'"{award_type_id}"="{award_id}"'
        )
        response = self._request("get", url)

        root = etree.fromstring(response.content)
        ns = {"api": NAMESPACE_URI}

        object_elems = root.findall(".//api:object", namespaces=ns)
        related_object_id = [
            elem.get("id") for elem in object_elems if elem is not None
        ]

        if len(related_object_id) == 0:
            error_msg = f"No awards found for {award_type_id}='{award_id}'"
            raise NoAwardsFoundError(error_msg)
        elif len(related_object_id) > 1:
            error_msg = (
                f"Multiple awards for {award_type_id}='{award_id}': {related_object_id}"
            )
            raise MultipleAwardsFoundError(error_msg)

        return related_object_id[0]

    def search_symplectic(self, query, search_type):
        """Search Symplectic for records matching the query."""
        url_base = f"{self.api_url}/publications?detail=full"
        if search_type == "title-keywords":
            url = f'{url_base}&query=title-keywords="{query}"'
        elif search_type == "first-author-name":
            url = f'{url_base}&query=first-author-name="{query}"'
        response = self._request("get", url)

        root = etree.fromstring(response.content)
        ns = {"api": NAMESPACE_URI}

        object_elems = root.findall(".//api:object", namespaces=ns)
        results = []
        for obj_elem in object_elems:
            obj_id = obj_elem.get("id")
            title = None
            doi = None
            record_native = obj_elem.find(".//api:record/api:native", namespaces=ns)
            if record_native is not None:
                title_field = record_native.find(
                    './/api:field[@name="title"]/api:text', namespaces=ns
                )
                if title_field is not None and title_field.text:
                    title = title_field.text
                doi_field = record_native.find(
                    './/api:field[@name="doi"]/api:text', namespaces=ns
                )
                if doi_field is not None and doi_field.text:
                    doi = doi_field.text

            if not doi or not doi.strip():
                continue

            item = {
                "id": obj_id,
                "title": title,
                "doi": doi,
            }
            results.append(item)

        return results
