"""Global test fixtures."""

import json
import os
import socket
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
import redis
from ic_data_repo.permissions import deposit_action
from invenio_access.permissions import ActionUsers, system_identity
from invenio_communities.proxies import current_communities
from invenio_rdm_records.fixtures.vocabularies import VocabulariesFixture
from invenio_rdm_records.proxies import current_rdm_records_service as records_service
from invenio_vocabularies.proxies import current_service as vocabularies_service

# The development services use databases 0-4.
REDIS_TEST_DBS = range(10, 15)


@pytest.fixture(autouse=True)
def mock_manifest():
    """Mock manifest to always return a value for theme.css."""
    with patch("flask_webpackext.manifest.JinjaManifest.__getitem__") as mock:
        mock.return_value = '<link rel="stylesheet" href="/static/dist/theme.css">'
        yield mock


def pytest_addoption(parser):
    """Add the option to use services that are already running."""
    parser.addoption(
        "--use-running-services",
        action="store_true",
        help=(
            "Use the local development services (invenio-cli services start) instead "
            "of starting test containers."
        ),
    )


def require_running_service(name, host, port):
    """Stop the test run with a clear message if a service isn't running."""
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        pytest.exit(
            f"{name} is not running on {host}:{port}. Start the development services "
            "with `invenio-cli services start`, or run the tests without "
            "--use-running-services.",
            returncode=1,
        )


@pytest.fixture(scope="session")
def opensearch_service(request):
    """Provide OpenSearch, in a container unless using running services."""
    if request.config.getoption("--use-running-services"):
        service = {"host": "localhost", "port": 9200}
        require_running_service("OpenSearch", **service)
        yield service
        return

    from testcontainers.opensearch import OpenSearchContainer

    with OpenSearchContainer("opensearchproject/opensearch:2.18.0") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(9200)

        # settings only for development. DO NOT use in production!
        container.with_env("bootstrap.memory_lock", "true")
        container.with_env("OPENSEARCH_JAVA_OPTS", "-Xms512m -Xmx512m")
        container.with_env("DISABLE_INSTALL_DEMO_CONFIG", "true")
        container.with_env("DISABLE_SECURITY_PLUGIN", "true")
        container.with_env("discovery.type", "single-node")

        yield {"host": host, "port": port}


@pytest.fixture(scope="session")
def redis_service(request):
    """Provide Redis, in a container unless using running services."""
    if request.config.getoption("--use-running-services"):
        service = {"host": "localhost", "port": 6379}
        require_running_service("Redis", **service)
        yield service
        return

    from testcontainers.redis import RedisContainer

    with RedisContainer() as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)

        yield {"host": host, "port": port}


@pytest.fixture(scope="session")
def broker_url(request):
    """Provide the message broker URL, in a container unless using running services."""
    # An in-memory broker keeps tests from reading or adding to development queues.
    if request.config.getoption("--use-running-services"):
        yield "memory://"
        return

    from testcontainers.rabbitmq import RabbitMqContainer

    with RabbitMqContainer() as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(5672)

        yield f"amqp://guest:guest@{host}:{port}/"


@pytest.fixture(scope="module")
def app_config(opensearch_service, redis_service, broker_url, app_config):
    """Update invenio app_config fixture for Redis/OpenSearch and webpack configs."""
    from ic_data_repo.config import settings

    # blank out sqlalchemy options as the defaults (inherited from
    # invenio_app_rdm.config) contain "pool_timeout" which is not valid for use with
    # the test sqlite database
    app_config["SQLALCHEMY_ENGINE_OPTIONS"] = ""

    # OpenSearch config.
    opensearch_host = opensearch_service["host"]
    opensearch_port = opensearch_service["port"]
    app_config["SEARCH_HOSTS"] = [{"host": opensearch_host, "port": opensearch_port}]
    # Keeps tests away from the development indices when using running services.
    app_config["SEARCH_INDEX_PREFIX"] = "test-ic-data-repo-"

    # Redis config.
    redis_host = redis_service["host"]
    redis_port = redis_service["port"]
    redis_url = f"redis://{redis_host}:{redis_port}"
    app_config["CACHE_TYPE"] = "redis"
    cache_db, session_db, result_db, ratelimit_db, identities_db = REDIS_TEST_DBS
    app_config["CACHE_REDIS_URL"] = f"{redis_url}/{cache_db}"
    app_config["IIIF_CACHE_REDIS_URL"] = f"{redis_url}/{cache_db}"
    app_config["ACCOUNTS_SESSION_REDIS_URL"] = f"{redis_url}/{session_db}"
    app_config["CELERY_RESULT_BACKEND"] = f"{redis_url}/{result_db}"
    app_config["RATELIMIT_STORAGE_URL"] = f"{redis_url}/{ratelimit_db}"
    app_config["COMMUNITIES_IDENTITIES_CACHE_REDIS_URL"] = (
        f"{redis_url}/{identities_db}"
    )

    # Message broker config.
    app_config["BROKER_URL"] = broker_url
    app_config["CELERY_BROKER_URL"] = broker_url

    # DataCite must be enabled for tests that mint DOIs.
    app_config["DATACITE_ENABLED"] = True
    app_config["DATACITE_TEST_MODE"] = True
    app_config["DATACITE_PREFIX"] = "10.1234"

    # ---- Webpack manifest configuration ----
    app_config["COLLECT_STORAGE"] = "flask_collect.storage.file"
    instance_path = app_config.get(
        "INSTANCE_PATH", os.environ.get("INVENIO_INSTANCE_PATH", "/tmp")
    )
    manifest_dir = os.path.join(instance_path, "static/dist")
    manifest_path = os.path.join(manifest_dir, "manifest.json")
    os.makedirs(manifest_dir, exist_ok=True)

    with open(manifest_path, "w") as f:
        json.dump(
            {
                "status": "done",
                "assets": {"theme.css": "/static/dist/theme.css"},
                "chunks": {},
                "publicPath": "/static/dist",
            },
            f,
        )

    theme_css_path = os.path.join(manifest_dir, "theme.css")
    with open(theme_css_path, "w") as f:
        f.write("/* Empty theme file */")

    app_config["WEBPACKEXT_MANIFEST_PATH"] = manifest_path
    # Let us create records without files for testing purposes.
    app_config["RDM_ALLOW_METADATA_ONLY_RECORDS"] = True

    # additional overrides below are to prevent configuration for external services
    # from being used in testing.
    return (
        settings.__dict__
        | app_config
        | {
            "SYMPLECTIC_API_URL": "",
            "SYMPLECTIC_API_SUBSCRIPTION_KEY": "",
            "SYMLECTIC_ENABLED": True,
            "SYMPLECTIC_RECORD_EXPORT_ENABLED": False,
            "SYMPLECTIC_USER_LINKS_ENABLED": False,
            "SYMPLECTIC_PUBLICATION_LINKS_ENABLED": False,
            "SYMPLECTIC_FUNDING_LINKS_ENABLED": False,
            "DATACITE_USERNAME": "",
            "DATACITE_PASSWORD": "",
        }
    )


@pytest.fixture(scope="module")
def create_app():
    """Provide the Flask app object used by tests."""
    from invenio_app.factory import (
        app_class,
        config_loader,
        create_app_factory,
        create_wsgi_factory,
        instance_path,
        static_folder,
        static_url_path,
    )
    from invenio_base.urls import create_invenio_apps_urls_builder_factory
    from invenio_base.wsgi import wsgi_proxyfix

    # The following code is boilerplate copied from:
    # https://github.com/inveniosoftware/invenio-app/blob/fcde4f4936d6e26338faf9cab81207b79843d2f5/invenio_app/factory.py#L87
    # The purpose of reproducing it here is so that a new app factory is created in the
    # pytest module scope. The root cause for needing this rather than just directly
    # using invenio_app.factory.create_app comes from:
    # https://github.com/inveniosoftware/invenio-base/blob/404908d766249d5114ccf465c0dfef00b484a3b2/invenio_base/app.py#L104-L106
    # The update to app_kwargs subtly makes the returned factory no longer idempotent.
    # The first time the factory is called the callables in app_kwargs are evaluated and
    # the results are stored in the app_kwargs dict. This includes temporary directory
    # paths that are linked to the pytest module scope. On subsequent calls to the
    # factory in another test module, the callables are not evaluated again and the
    # previous temporary directory paths are no longer valid. This causes subtle issues
    # with the resultant app e.g. the paths passed to the Jinja2 template loader are no
    # longer valid and Helix template overrides are not applied.

    # This may need revision on Invenio upgrade.

    create_api = create_app_factory(
        "invenio",
        config_loader=config_loader,
        blueprint_entry_points=["invenio_base.api_blueprints"],
        extension_entry_points=["invenio_base.api_apps"],
        converter_entry_points=["invenio_base.api_converters"],
        finalize_app_entry_points=["invenio_base.api_finalize_app"],
        wsgi_factory=wsgi_proxyfix(),
        instance_path=instance_path,
        root_path=instance_path,
        app_class=app_class(),
        urls_builder_factory=create_invenio_apps_urls_builder_factory(
            "SITE_API_URL",
            "SITE_UI_URL",
            {
                "blueprints": ["invenio_base.blueprints"],
                "converters": ["invenio_base.converters"],
            },
        ),
    )
    return create_app_factory(
        "invenio",
        config_loader=config_loader,
        blueprint_entry_points=["invenio_base.blueprints"],
        extension_entry_points=["invenio_base.apps"],
        converter_entry_points=["invenio_base.converters"],
        finalize_app_entry_points=["invenio_base.finalize_app"],
        wsgi_factory=wsgi_proxyfix(create_wsgi_factory({"/api": create_api})),
        instance_path=instance_path,
        static_folder=static_folder,
        root_path=instance_path,
        static_url_path=static_url_path(),
        app_class=app_class(),
        urls_builder_factory=create_invenio_apps_urls_builder_factory(
            "SITE_UI_URL",
            "SITE_API_URL",
            {
                "blueprints": ["invenio_base.api_blueprints"],
                "converters": ["invenio_base.api_converters"],
            },
        ),
    )


@pytest.fixture(scope="module")
def instance_path(instance_path):
    """Extend the instance_path fixture to project templates.

    This PR makes our overriden templates at the project level available within the
    temporary instance directory used by the tests via symlink.
    """
    src_dir = Path(__file__).resolve().parent.parent / "templates"
    dest_dir = Path(instance_path) / "templates"
    os.symlink(src_dir, dest_dir)
    yield instance_path


@pytest.fixture
def vocabularies(db):
    """Load vocabularies."""
    vocabularies = VocabulariesFixture(
        system_identity,
        Path(__file__).parent / "data/vocabularies.yaml",
        delay=False,
    )
    vocabularies.load()
    vocabularies_service.indexer.refresh()


@pytest.fixture
def flush_redis(redis_service):
    """Remove all data from redis.

    This fixture can be used to flush all data from the redis after a test is run.
    Some invenio features, notably the permission system, persist data in the cache
    which can cause contamination between tests.
    """
    yield
    for i in REDIS_TEST_DBS:
        client = redis.Redis(
            host=redis_service["host"], port=redis_service["port"], db=i
        )
        client.flushdb()


@pytest.fixture
def app(app, flush_redis):
    """Override the existing app fixture to add flush_redis teardown."""
    return app


@pytest.fixture
def user(UserFixture, app, db):
    """An initialised user."""
    u = UserFixture(
        email="foo@bar.com",
        password="password",
        username="abc123",
    )
    u.create(app, db)
    return u


@pytest.fixture
def user_client(user, client):
    """A client logged in as the user fixture."""
    return user.login(client)


@pytest.fixture
def db(db):
    """Test scoped database fixture.

    Extends the implementation from pytest_invenio to ensure that a transaction is
    started for sqlite databases. This makes sure that each test has a dedicated
    transaction that is rolled back at the end to provide test isolation. Sqlite by
    default defers transaction creation which can cause issues with rollbacks.
    """
    connection = db.session.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("BEGIN")
    return db


@pytest.fixture
def record_data():
    """Simple record data."""
    return {
        "metadata": {
            "title": "Test Record",
            "description": "This is a test record.",
            "resource_type": {"id": "dataset"},
            "creators": [
                {
                    "person_or_org": {
                        "type": "personal",
                        "given_name": "Neo",
                        "family_name": "Anderson",
                    },
                    "role": "the one",
                },
            ],
            "rights": [{"id": "cc-by-4.0"}],
        },
        "files": {"enabled": False},
    }


@pytest.fixture
def record_tester(location, vocabularies, record_data, user_depositor):
    """Return a class to test creating a new record."""

    class _Record:
        def __init__(self):
            self.id = None
            self.data = deepcopy(record_data)

        def create(self, identity=user_depositor.identity):
            draft = records_service.create(identity, self.data)
            self.id = draft.id
            return draft

        def update_draft(self, identity=user_depositor.identity):
            return records_service.update_draft(identity, self.id, self.data)

        def publish(self, identity=user_depositor.identity):
            return records_service.publish(identity, self.id)

        def new_version(self, identity=user_depositor.identity):
            draft = records_service.new_version(identity, self.id)
            self.id = draft.id
            return draft

        def create_doi(self, identity=user_depositor.identity):
            return records_service.pids.create(
                identity, self.id, "doi", provider="datacite"
            )

    return _Record()


@pytest.fixture
def files_tester(user_depositor):
    """Return a class to test adding files to a draft record."""

    class _DraftFiles:
        def __init__(self, record_id, files_data):
            self.record_id = record_id
            self.data = files_data

        def init(self, identity=user_depositor.identity):
            return records_service.draft_files.init_files(
                identity, self.record_id, data=self.data
            )

        def upload(self, identity=user_depositor.identity):
            return [
                records_service.draft_files.set_file_content(
                    identity,
                    self.record_id,
                    data["key"],
                    BytesIO(b"Test file content"),
                )
                for data in self.data
            ]

        def commit(self, identity=user_depositor.identity):
            return [
                records_service.draft_files.commit_file(
                    identity, self.record_id, data["key"]
                )
                for data in self.data
            ]

    return _DraftFiles


@pytest.fixture
def permission_manager(db, user):
    """Fixture for granting and revoking described file permissions."""

    class _DescribedFilePermission:
        def __init__(self, action, user_id=user.user.id):
            self.action_user = ActionUsers.allow(action, user_id=user_id)

        def grant(self):
            db.session.add(self.action_user)
            db.session.flush()

        def revoke(self):
            db.session.delete(self.action_user)
            db.session.flush()

    return _DescribedFilePermission


@pytest.fixture
def user_depositor(user, permission_manager):
    """Give the user fixture permission to create deposits."""
    permission_manager(deposit_action, user.user.id).grant()
    return user


@pytest.fixture
def icl_community(db, location):
    """Create the icl community required for deposit view function."""
    data = {
        "slug": "icl",
        "metadata": {
            "title": "Imperial College London",
            "description": "The Imperial College London community.",
        },
        "access": {
            "visibility": "public",
            "member_policy": "open",
            "record_policy": "open",
            "review_policy": "members",
        },
    }
    community = current_communities.service.create(system_identity, data)
    db.session.commit()
    return community
