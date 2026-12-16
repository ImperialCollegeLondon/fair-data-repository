# Copilot Instructions

## Project Overview

**Helix** is an [InvenioRDM](https://inveniordm.docs.cern.ch/) instance customised for Imperial College London, deployed as a research data repository (FAIR data). It supports dataset-only deposits with a centralised review/approval workflow and Imperial SSO login.

## Tech Stack

- **Python 3.14** with uv for dependency management
- **InvenioRDM ~14.0** (Flask-based, with Celery, PostgreSQL, Redis, RabbitMQ, OpenSearch)
- **Docker / Docker Compose** for local services
- **Helm** for Kubernetes (AKS) deployment
- **ProperDocs + Material** for documentation (in `docs/`)

## Project Structure

```
/                        # Root: pyproject.toml, uv.lock, invenio.cfg, docker-compose files
  site/
    ic_data_repo/        # Main Python package (InvenioRDM extension)
      config/            # Environment-specific config modules
      auth/              # Imperial SSO OAuth integration
      symplectic/        # Symplectic Elements integration
      permissions.py     # Custom access/deposit permissions
      views.py           # Blueprint views
      tasks.py           # Celery tasks
      imperial_schema.py # Custom metadata schema (datasets only)
  tests/                 # Pytest tests (unit + integration, no e2e by default)
  app_data/              # Controlled vocabularies and application data
  test_data/             # Scripts to seed realistic test data
  templates/             # Jinja2 template overrides
  assets/                # Frontend asset overrides
  docs/                  # MkDocs documentation source
```

## Build & Run Commands

```bash
# Create Python virtual environment, symlink static content and build frontend assets
invenio-cli install

# Start backend services (PostgreSQL, Redis, RabbitMQ, OpenSearch)
invenio-cli services start

# Run tests (excludes e2e)
uv run pytest -p no:warnings -m "not e2e"

# Run e2e tests only
uv run pytest -m e2e

# Build documentation
uv run properdocs build

# Run Python commands with an intialised flask app
uv run invenio shell -c "print(app.config)"
```

## Configuration

`invenio.cfg` loads settings from the module specified by `INVENIO_SETTINGS_MODULE` (default: `ic_data_repo.config`). Override per environment by pointing to a different module in `site/ic_data_repo/config/`.

## Code Conventions

- **Formatter and linter**: `ruff`
- **Type checking**: `mypy` (strict generics; run via pytest-mypy)
- Pre-commit hooks enforce all of the above; run `pre-commit install` after checkout
- Tests live in `tests/`; use `testcontainers` for integration tests requiring services (`--use-running-services` uses the local development services instead)

## Key Entry Points

- `site/setup.cfg` — package entry points (blueprints, Celery tasks, Webpack, extensions)
- `ic_data_repo/ext.py` — `ImperialExtension` and `SymplecticExt` Flask extensions
- `ic_data_repo/permissions.py` — `deposit_action` and custom permission policies

## Knowledge Base

Furter detailed documentation to support AI agents is provided in the
`docs/knowledge_base` directory. Read this before starting any development task. Start
with `index.md`, and selectively pull in further information as required based on user
requests.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (`ImperialCollegeLondon/fair-data-repository`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role triage vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`docs/knowledge_base/`). See `docs/agents/domain.md`.
