# Service Monitor

## 1. Project Overview

Service Monitor is an undergraduate Computer Science project for practicing full-stack software engineering. It lets authenticated users register HTTP or HTTPS endpoints, run checks, and review saved availability and incident history. The project is an educational modular monolith, not a commercial monitoring platform or production observability service.

## 2. Features

- Register and sign in with email and password. Passwords are stored as Argon2id hashes and the API issues short-lived JWT bearer tokens.
- Create, edit, list, and delete services owned by the signed-in user. A service can be included in or paused from scheduled monitoring.
- Run a manual HTTP GET check for an owned service, including a paused service.
- Run a process-local scheduled sweep for active services and save individual check results.
- Treat HTTP status codes 200 through 399 as available. Other HTTP statuses, request failures, and rejected destinations are unavailable outcomes.
- Browse check history with limit/offset pagination. The API supports availability and date filters; the frontend provides availability filtering.
- Track incidents from failed checks through recovery, with Open/Resolved filtering and pagination.
- Review a dashboard, manage services, inspect saved check and incident history, and switch between light and dark themes in a responsive React interface.
- Check application and database health through the health API routes.

## 3. Technology Stack

| Area | Technologies |
| --- | --- |
| Frontend | React, TypeScript, React Router, Vite, CSS |
| Backend | Python 3.14, FastAPI, Pydantic, SQLAlchemy, APScheduler, HTTPX2 2.18.1, HTTPCore2 2.18.1 |
| Database | PostgreSQL 18, Alembic, Psycopg |
| Infrastructure | Docker Compose |
| Testing and quality | Pytest, Vitest, Testing Library, TypeScript typecheck, Pylint |

The dependency manifests are `backend/requirements.txt`, `requirements-dev.txt`, `frontend/package.json`, and `frontend/package-lock.json`. Most backend dependencies use compatible ranges or resolver defaults; HTTPX2 and HTTPCore2 are pinned to the tested 2.18.1 pair.

## 4. Architecture

The backend is a modular monolith. FastAPI routes handle HTTP requests, Pydantic schemas validate input and shape responses, service modules apply business rules, and SQLAlchemy models use a shared PostgreSQL database. Alembic revisions define the schema history. A synchronous APScheduler background job runs inside the API process.

The Vite frontend sends JSON requests to the API. During local development, Vite proxies `/auth`, `/services`, and `/health` to `http://127.0.0.1:8000`. The frontend keeps the bearer token in React memory and sends it in the `Authorization` header for protected requests. The development proxy is not a production deployment configuration.

## 5. Project Structure

```text
service-monitor/
|-- backend/
|   |-- app/
|   |   |-- __init__.py
|   |   |-- main.py
|   |   |-- api/
|   |   |   |-- __init__.py
|   |   |   |-- dependencies.py
|   |   |   |-- router.py
|   |   |   `-- routes/ (__init__.py, auth.py, health.py, services.py)
|   |   |-- core/ (__init__.py, config.py, scheduler.py, security.py)
|   |   |-- database/ (__init__.py, base.py, session.py)
|   |   |-- models/ (__init__.py, user.py, service.py, service_check.py, incident.py)
|   |   |-- schemas/ (__init__.py, auth.py, service.py, service_check.py, incident.py)
|   |   |-- scripts/ (__init__.py, reset_user_password.py)
|   |   `-- services/ (__init__.py, auth_service.py, service_service.py, monitoring_service.py, service_check_service.py, incident_service.py)
|   |-- alembic/
|   |   |-- env.py
|   |   |-- script.py.mako
|   |   `-- versions/ (85ffdd88661e, 6a1f4cc09e27, a32f9c7d1e84)
|   |-- tests/ (conftest.py, test_auth.py, test_health.py, test_incident_migration.py, test_incidents.py, test_monitoring.py, test_monitoring_security.py, test_scheduler.py, test_services.py)
|   |-- alembic.ini
|   `-- requirements.txt
|-- database/scripts/.gitkeep
|-- docs/ (.gitkeep, database.md)
|-- frontend/
|   |-- src/
|   |   |-- app/ (App.tsx, App.test.tsx, auth.test.tsx, checks.test.tsx, incidents.test.tsx, inventory-navigation.test.tsx, services.test.tsx)
|   |   |-- components/
|   |   |   |-- auth/ (FieldError.tsx, RouteGuards.tsx)
|   |   |   |-- common/ (EmptyState.tsx)
|   |   |   |-- icons/ (Icon.tsx)
|   |   |   |-- layout/ (AppShell.tsx, PageHeader.tsx, ThemeToggle.tsx)
|   |   |   `-- services/ (DeleteServiceDialog.tsx, ServiceForm.tsx, ServiceInventory.tsx)
|   |   |-- hooks/ (AuthProvider.tsx, ServicesProvider.tsx, ThemeProvider.tsx)
|   |   |-- pages/ (DashboardPage.tsx, EditServicePage.tsx, LoginPage.tsx, NewServicePage.tsx, NotFoundPage.tsx, RegisterPage.tsx, ServiceDetailsPage.tsx, ServiceSectionPage.tsx, ServicesPage.tsx)
|   |   |-- services/ (auth.ts, authValidation.ts, http.ts, serviceApi.ts)
|   |   |-- styles/ (global.css, tokens.css)
|   |   |-- test/setup.ts
|   |   |-- types/ (auth.ts, service.ts)
|   |   |-- main.tsx
|   |   `-- vite-env.d.ts
|   |-- index.html
|   |-- package.json
|   |-- package-lock.json
|   |-- tsconfig.json
|   `-- vite.config.ts
|-- .env.example
|-- .gitignore
|-- .pylintrc
|-- compose.yaml
|-- pytest.ini
|-- requirements-dev.txt
`-- README.md
```

Tracked `.gitkeep` placeholders also remain under `frontend/src/components`, `frontend/src/hooks`, `frontend/src/pages`, `frontend/src/services`, `frontend/src/styles`, and `frontend/src/types`.

## 6. Prerequisites

The versions verified in the local validation environment were Python 3.14.6, FastAPI 0.165.0, Pydantic 2.14.4, SQLAlchemy 2.1.9, Alembic 1.20.1, APScheduler 3.11.3, HTTPX2 2.18.1, and HTTPCore2 2.18.1. Frontend tools were Node.js 24.18.0, npm 11.16.0, React 19.3.1, React Router 8.5.4, Vite 8.4.3, TypeScript 7.0.2, and Vitest 5.1.2. Docker 29.9.3 and Docker Compose 5.7.1 were available; the Compose file selects the PostgreSQL `postgres:18` image. Vite 8 requires Node.js `^20.19.0 || >=22.12.0`; Node.js 24 satisfies that requirement. These are validation-environment versions, not a promise that every backend dependency is pinned to that version.

Docker Desktop or Docker Engine with the Compose plugin is needed for the bundled database. The Python and Node.js commands below assume Windows PowerShell at the repository root. Use `npm.cmd` in PowerShell environments where script execution policy blocks `npm.ps1`.

## 7. Environment Configuration

Create a local environment file from the checked-in template:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` locally. Set a private `POSTGRES_PASSWORD` and replace the `JWT_SECRET_KEY` placeholder with a randomly generated value of at least 32 bytes. Generate a value locally with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Do not paste the generated value into source files, documentation, or commits. `.env` is ignored by Git; `.env.example` contains placeholders only. The application reads the repository-root `.env` file. Docker Compose requires `POSTGRES_PASSWORD`; the database name and user default to `service_monitor` if their variables are omitted.

| Variable | Purpose | Application default or constraint |
| --- | --- | --- |
| `POSTGRES_DB` | PostgreSQL database name | Required by the application; the template uses `service_monitor`. |
| `POSTGRES_USER` | PostgreSQL role | Required by the application; the template uses `service_monitor`. |
| `POSTGRES_PASSWORD` | PostgreSQL role password | Required; set a private value locally. |
| `POSTGRES_HOST` | Database host | `127.0.0.1`. |
| `POSTGRES_PORT` | Host database port | `5433`, matching Compose. |
| `JWT_SECRET_KEY` | HS256 signing secret | Required for application startup; at least 32 bytes and not the template placeholder. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT lifetime | `20`; accepted range is 1 through 1,440 minutes. |
| `MONITORING_INTERVAL_SECONDS` | Scheduled sweep interval | `60`; must be a positive integer. |
| `MONITORING_TIMEOUT_SECONDS` | HTTP request timeout after DNS resolution | `10`; must be finite and greater than zero. |

## 8. Database Setup

The `compose.yaml` file defines one service named `db` using PostgreSQL 18. It binds the container's port 5432 to `127.0.0.1:5433` on the host and stores data in the named `postgres_data` volume.

```powershell
docker compose up -d db
```

After the database is ready and the virtual environment has been created as described in Section 9, apply the checked-in schema revisions to the local database:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
```

This command changes the local database schema. It is part of setup, not required on each application restart. Do not use `docker compose down -v` unless you intend to remove the database volume and its data.

## 9. Backend Installation

From the repository root, create a Python 3.14 virtual environment:

```powershell
py -3.14 -m venv .venv
```

PowerShell activation, when allowed by the local execution policy:

```powershell
.\.venv\Scripts\Activate.ps1
```

If activation scripts are restricted, use the virtual environment's Python executable directly as in the commands below. Install runtime dependencies plus the repository's development linter with:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

For application and test dependencies without Pylint, use `backend/requirements.txt` instead. Start FastAPI with Uvicorn from the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

The interactive API documentation is available at `http://127.0.0.1:8000/docs` while the backend is running.

## 10. Frontend Installation

Open a separate PowerShell terminal at the frontend directory and install the exact lockfile dependency set:

```powershell
Set-Location frontend
npm.cmd ci
```

Start Vite in that terminal:

```powershell
npm.cmd run dev
```

The frontend is served at Vite's local development URL, normally `http://localhost:5173`. The development server proxies API requests to the backend.

Other frontend commands, run from `frontend/`, are:

```powershell
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
```

`npm.cmd run build` runs TypeScript typechecking before creating the production assets in `frontend/dist/`. The generated directory is ignored by Git. A production serving/deployment setup is not included in this project.

## 11. Running the Application

Use separate terminals and start the services in this order:

1. **PostgreSQL:** from the repository root, run `docker compose up -d db`. Apply the Alembic setup command in Section 8 the first time.
2. **Backend:** from the repository root, start Uvicorn with the command in Section 9. Keep this terminal running.
3. **Frontend:** from `frontend/`, start Vite with `npm.cmd run dev`. Keep this terminal running.

Stop the backend and frontend with `Ctrl+C` in their terminals. Stop PostgreSQL with `docker compose down` from the repository root; this preserves `postgres_data`.

## 12. API Overview

Registration and login are public. `/auth/me` and every `/services` route require `Authorization: Bearer <token>`. The health routes do not require a token.

| Method | Path | Authentication | Purpose |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | Public | Register an account; returns the public profile. |
| `POST` | `/auth/login` | Public | Verify credentials and issue a bearer token. |
| `GET` | `/auth/me` | Bearer token | Return the current user's public profile. |
| `GET` | `/health` | Public | Check that the application responds. |
| `GET` | `/health/db` | Public | Check database connectivity. |
| `POST` | `/services` | Bearer token | Create a service for the current user. |
| `GET` | `/services` | Bearer token | List owned services; optional `is_active` filter. |
| `GET` | `/services/{service_id}` | Bearer token | Retrieve one owned service. |
| `PATCH` | `/services/{service_id}` | Bearer token | Update supplied fields on an owned service. |
| `DELETE` | `/services/{service_id}` | Bearer token | Delete an owned service and its cascading history. |
| `POST` | `/services/{service_id}/checks` | Bearer token | Run and save a manual check. |
| `GET` | `/services/{service_id}/checks` | Bearer token | Read check history. Supports `start_date`, `end_date`, `is_available`, `limit`, and `offset`. |
| `GET` | `/services/{service_id}/incidents` | Bearer token | Read incident history. Supports `status`, `limit`, and `offset`. |

Check and incident history pages default to 50 records, accept `limit` from 1 to 100, and use a nonnegative `offset`. A service check history date range uses timezone-aware ISO 8601 values; `start_date` is inclusive and `end_date` is exclusive. The history endpoints return lists without a total-count field. Invalid request fields and query values return `422`. Missing and unowned services both return `404`.

## 13. Monitoring Behavior

The scheduler runs a synchronous sweep every `MONITORING_INTERVAL_SECONDS` seconds, beginning after the first interval. It checks active services in sequence. Paused services are skipped by scheduled sweeps, but an owner can run a manual check on one. HTTP GET requests have the configured HTTPX2 timeout and do not follow redirects. A status from 200 through 399 is recorded as available; other status codes and request failures are unavailable. The response body is not downloaded, and response time is measured after DNS resolution through receipt of response headers.

Each result is persisted separately. Persistence failure for one result is logged and does not stop later services in the sweep. A manual result is returned with `201` when it is persisted; an endpoint failure is still a saved unavailable result. If persistence fails, the manual check API returns an error.

Before connection, the monitor resolves a hostname synchronously, validates every returned address as globally routable, and uses a validated numeric address as the request URL host. It preserves the original HTTP authority in the `Host` header and the original hostname for HTTPS SNI. HTTPX2 keeps its default `trust_env=True`: without an environment-configured proxy, HTTPcore2 uses the numeric URL host for the TCP connection; with a proxy, the socket can instead go through that proxy. A direct connection to the validated IP is therefore not guaranteed when a proxy is configured. DNS resolution has no separate hard deadline and is not bounded by the HTTP request timeout. See Section 17 for the verification limits.

## 14. Incident Lifecycle

An unavailable manual or scheduled check opens an incident if the service has no open incident. Further unavailable checks leave that incident open. The next available check resolves it using the check timestamp. If a later outage occurs, it opens a new incident. Open and resolved incidents remain in history. A partial unique database index permits at most one open incident per service.

## 15. Database Design

The schema has four tables: `users`, `services`, `service_checks`, and `incidents`. Integer identity primary keys are used throughout. A service belongs to a user through a cascading foreign key. Checks and incidents belong to a service through cascading foreign keys. User email is unique; service ownership is indexed; check and incident histories have descending timestamp indexes. Check rows constrain HTTP status codes to 100-599 and response time to nonnegative values. Incident status and resolution timestamps are constrained for consistency, with a partial unique index for one open incident per service.

The repository has three linear Alembic revisions: `85ffdd88661e` creates the initial tables; `6a1f4cc09e27` adds `services.is_active`; and `a32f9c7d1e84` adds the partial unique open-incident index. Detailed columns, relationships, constraints, indexes, and migration notes are in [docs/database.md](docs/database.md).

## 16. Security

- Passwords are hashed with the recommended Argon2id configuration and are never returned by the API.
- JWTs use HS256, have required expiration and subject claims, and are rejected unless the signing key is configured with at least 32 bytes and is not the example placeholder. Application startup validates this configuration.
- Service, check, and incident queries are scoped to the authenticated persisted user. Unknown and unowned services share a `404` response.
- Pydantic request schemas validate fields, reject extra properties, reject URL user information, and limit service descriptions to 1,000 characters. API validation responses omit submitted input values.
- Monitoring rejects non-HTTP(S), credential-bearing, scoped IPv6, and non-global destination addresses. All DNS answers must pass validation before a destination is selected.
- Monitoring puts the selected numeric address in the request URL, keeps the original `Host` and HTTPS SNI, verifies TLS certificates, disables redirects, and creates/closes a separate HTTP client for each check.

These controls reduce several risks but do not establish complete protection from every SSRF scenario or make the application production hardened.

## 17. Known Limitations

- Synchronous DNS resolution has no independent hard deadline. The HTTP request timeout starts after DNS resolution.
- DNS pinning has been checked with request-construction tests using HTTPX2 MockTransport and HTTPcore2 source inspection. A dedicated live TCP destination test has not been performed; the MockTransport tests do not prove a real socket connected to the pinned IP. HTTPX2 also honors proxy environment settings by default when no custom transport is supplied, and proxy-configured routing was not tested here.

- The application has no application-level rate limiting.
- The scheduler is process-local. Multiple workers do not coordinate their jobs and may duplicate scheduled checks.
- There is no user-facing password recovery or email-verification flow. A local administrative password utility exists in the backend.
- No production deployment configuration or public-internet deployment readiness is provided.

## 18. Testing

Run the backend checks from the repository root with the virtual environment active:

```powershell
python -m pytest -v -p no:cacheprovider
python -m pip check
python -m pylint backend/app backend/tests --score=y
python -m alembic -c backend/alembic.ini heads
```

Run frontend checks from `frontend/`:

```powershell
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
```

The latest full-project Pylint run rated 9.92/10 and exited with code 1 because the current fail-under threshold is 10/10. Its remaining diagnostics were convention/refactoring messages; no fatal, error, or warning diagnostics were reported.

Pytest and Vitest are automated suites. Backend tests use isolated database fixtures, and monitoring HTTP tests use mocked transports; they do not constitute live TCP pinning validation or a live external-service health check. The isolated migration tests exercise migration functions in temporary SQLite databases. `alembic heads` reports the checked-in migration head without applying migrations. Live manual runtime checks should be reported separately from these automated results.

## 19. Academic Scope

The project demonstrates modular software design, REST API modeling, authentication and authorization, password hashing, input validation, relational schema design, migrations, transactions, indexes, concurrency control, HTTP client behavior, SSRF risk reduction, state-driven user interfaces, client-side API error handling, and automated testing. Its scope is intentionally suitable for incremental undergraduate study rather than commercial monitoring or production operations.
