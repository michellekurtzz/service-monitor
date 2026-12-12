# Service Monitor

Service Monitor is an academic project developed to practice backend development, database modeling, and automated service monitoring with Python. The API registers services for a configured development owner, checks active services periodically, and stores monitoring results in PostgreSQL.

## Current features

- `GET /health` and `GET /health/db` health endpoints.
- Service registration and management through create, list, retrieve, update, and delete endpoints for the configured development owner.
- Automatic availability checks for active services, with request timeouts, no redirect following, and per-service failure isolation.
- Immediate manual checks for owned services, including inactive services, without changing their automatic monitoring setting.
- Periodic execution of the monitoring sweep using a process-local APScheduler job.
- Monitoring results stored in PostgreSQL when persistence succeeds. Each result is persisted separately when possible; persistence failures are logged and do not stop later checks.
- Incident lifecycle shared by automatic and manual checks, with paginated history for an owned service.
- SQLAlchemy models and Alembic migrations for users, services, service checks, and incidents.
- Automated tests for the API, monitoring engine, and scheduler, written with Pytest.

HTTP responses with status codes from 200 through 399 count as available. Other status codes and request failures count as unavailable. Monitoring history can be read through `GET /services/{service_id}/checks`.

## Future improvements

- User registration, login, password hashing, authentication, and per-user authorization are not implemented. The API is unauthenticated and uses one configured development owner. Expose it only in a trusted local development environment.
- The frontend directories are scaffolding; a React application and dashboard are not implemented.
- Notifications, reporting, multi-process scheduling, and production deployment are outside the current scope.

## Technologies used

- **Backend:** Python 3.14, FastAPI, Pydantic Settings, synchronous SQLAlchemy
- **Database:** PostgreSQL 18, Alembic
- **Scheduling:** APScheduler 3.x (`>=3.11.3,<4`) with a process-local background scheduler
- **HTTP checks:** `httpx2`
- **Frontend scaffold:** React, Vite, TypeScript, and CSS (not implemented yet)
- **Development:** Docker Compose, Pytest

## Project structure

```text
service-monitor/
├── backend/
│   ├── app/
│   │   ├── api/routes/       # Health and service routes
│   │   ├── core/             # Settings and scheduler
│   │   ├── database/         # SQLAlchemy base and session
│   │   ├── models/           # User, service, check, and incident models
│   │   ├── schemas/          # Service request and response schemas
│   │   └── services/         # Service CRUD and monitoring engine
│   ├── alembic/versions/     # Checked-in schema revisions
│   ├── tests/                # API, scheduler, and monitoring tests
│   ├── alembic.ini
│   └── requirements.txt
├── database/scripts/         # Empty setup-script directory
├── docs/database.md
├── frontend/src/             # Empty frontend scaffold directories
├── compose.yaml
├── pytest.ini
├── .env.example
└── README.md
```

## How to run locally

The following commands are for PowerShell from the repository root. Copy the example environment file, then edit `.env` locally and set a private `POSTGRES_PASSWORD`. Before using service endpoints, create the initial development-owner row in `users` manually through a local database client such as DBeaver, then set `SERVICE_MONITOR_DEV_USER_ID` to that row's ID. There is currently no registration endpoint or seed script; the API returns `503` if the setting is missing or does not identify an existing user. Do not commit `.env`.

Create the virtual environment and install backend dependencies:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

Start PostgreSQL 18 with the repository's `compose.yaml`. The database is available on `127.0.0.1:5433` and its data is stored in the `postgres_data` Docker volume.

```powershell
docker compose up -d db
```

Apply the checked-in Alembic migrations and, if needed, inspect the database revision:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini current
```

## Environment variables

| Variable | Purpose | Default or expected configuration |
| --- | --- | --- |
| `POSTGRES_DB` | PostgreSQL database name used by the application. | No application default; configure it. `.env.example` uses `service_monitor`, which also matches the Compose fallback. |
| `POSTGRES_USER` | PostgreSQL role used by the application. | No application default; configure it. `.env.example` uses `service_monitor`, which also matches the Compose fallback. |
| `POSTGRES_PASSWORD` | Password for the PostgreSQL role. | No default; set a private local value. `.env.example` contains a placeholder. |
| `SERVICE_MONITOR_DEV_USER_ID` | Existing `users.id` that owns services until authentication is implemented. | Unset by default; set it to a positive ID for an existing user before using `/services`. |
| `MONITORING_INTERVAL_SECONDS` | Time between automatic monitoring sweeps. | Defaults to 60 seconds; `.env.example` sets `60`. Must be a positive whole number. |
| `MONITORING_TIMEOUT_SECONDS` | Timeout, in seconds, applied to each monitoring request's connection, read, write, and pool operations. | Defaults to 10 seconds; `.env.example` includes a commented example of `10`. Must be greater than zero. |

## Start the API

Activate the virtual environment and start Uvicorn from the repository root:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --app-dir backend --reload
```

The interactive Swagger UI is available at <http://127.0.0.1:8000/docs>. The API routes currently include:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Check that the application process is responding. |
| `GET` | `/health/db` | Check database connectivity. |
| `POST` | `/services` | Create a service for the configured development owner. |
| `GET` | `/services` | List that owner's services; optionally filter with `?is_active=true` or `?is_active=false`. |
| `GET` | `/services/{service_id}` | Retrieve one of that owner's services. |
| `POST` | `/services/{service_id}/checks` | Immediately check one of that owner's services and store the result. |
| `GET` | `/services/{service_id}/checks` | Retrieve paginated monitoring history for one of that owner's services. |
| `GET` | `/services/{service_id}/incidents` | Retrieve paginated incident history for one of that owner's services. |
| `PATCH` | `/services/{service_id}` | Update one of that owner's services. |
| `DELETE` | `/services/{service_id}` | Delete a service and its related check and incident records. |

### Create a monitored service

`POST /services` accepts this JSON payload and creates the service for the configured development owner:

```json
{
  "name": "Google",
  "url": "https://www.google.com",
  "description": "Website monitoring",
  "is_active": true
}
```

Test this request through the [Swagger UI](http://127.0.0.1:8000/docs).

### Manual checks

`POST /services/{service_id}/checks` runs a check immediately using the URL already stored for that service; the request has no body. It can check an inactive service without changing `is_active`. If the result is persisted, the API returns `201` even when the destination returns an HTTP error or the request times out or cannot connect. These results appear in the same history returned by `GET /services/{service_id}/checks`.

### Monitoring history

`GET /services/{service_id}/checks` returns checks for a service owned by the configured development owner. Results are ordered newest first, with check ID as a tie-breaker. The endpoint returns an empty list when the service has no checks and `404` when the service is missing or not owned by the configured user.

| Query parameter | Purpose and default |
| --- | --- |
| `start_date` | Optional timezone-aware ISO 8601 datetime; inclusive lower bound. |
| `end_date` | Optional timezone-aware ISO 8601 datetime; exclusive upper bound. |
| `is_available` | Optional availability filter (`true` or `false`). |
| `limit` | Page size; defaults to 50 and accepts values from 1 to 100. |
| `offset` | Number of records to skip; defaults to 0 and must be nonnegative. |

When both dates are provided, `start_date` must be earlier than `end_date`. The response is a list without a total-count field. For example:

```json
[
  {
    "id": 57,
    "service_id": 12,
    "is_available": true,
    "status_code": 200,
    "response_time_ms": 86,
    "error_message": null,
    "checked_at": "2026-01-01T12:00:00Z"
  }
]
```

### Incident history

`GET /services/{service_id}/incidents` returns incidents for a service owned by the configured development owner. A missing or unowned service returns `404`; a service without incidents returns `200` with `[]`. The response is a list without a total-count field, ordered by `opened_at` descending and then `id` descending.

| Query parameter | Purpose and default |
| --- | --- |
| `status` | Optional filter; accepts `open` or `resolved`. Omitted status includes both. |
| `limit` | Page size; defaults to 50 and accepts values from 1 to 100. |
| `offset` | Number of records to skip; defaults to 0 and must be nonnegative. |

Invalid status, limit, or offset values return `422`.

An open incident has `resolved_at: null`. Its `opened_at` comes from the unavailable check that opened it. A successful check resolves it using that check's timestamp. A later outage opens a separate incident. Automatic and manual checks share this lifecycle. Incident duration can be derived from `opened_at` and `resolved_at`; duration is not stored.

The response exposes only incident ID, service ID, title, description, status, and lifecycle timestamps. For an open incident, `resolved_at` is `null`:

```json
[
  {
    "id": 8,
    "service_id": 12,
    "title": "Service unavailable",
    "description": "Opened after an unavailable service check.",
    "status": "open",
    "opened_at": "2026-01-01T12:00:00Z",
    "resolved_at": null
  }
]
```

## How monitoring works

The FastAPI lifespan starts one process-local APScheduler instance when the application starts and waits for its synchronous monitoring job to finish during shutdown. The first sweep runs after the configured interval, and subsequent sweeps run at the same interval.

Each sweep sends HTTP GET requests to active services (`is_active = true`), one at a time. The system attempts to persist a separate row in `service_checks` for each result. Persistence failures are logged and do not prevent subsequent service checks from continuing.

New URLs containing embedded usernames or passwords are rejected. Legacy credential-bearing URLs are sanitized in API responses and rejected by the monitor. Existing database values are not automatically rewritten.

Before sending a request, the monitor checks literal IP addresses directly and resolves hostnames. It rejects destinations if any resulting IPv4 or IPv6 address is not globally routable. This is an initial SSRF safeguard: DNS results are not pinned to the HTTP connection, so DNS rebinding is still possible. DNS resolution is synchronous and is not covered by the HTTP request timeout.

The recorded response time measures the time until the response headers are received. The response body is not downloaded. Monitoring and incident history are stored in PostgreSQL and can be retrieved through their service history endpoints above.

See the environment-variable table for the monitoring interval and request-timeout defaults. Overlapping monitoring runs are skipped within this application process. Multiple application processes are not coordinated and are not supported by this project.

## Run the tests

From the repository root, with the virtual environment active:

```powershell
python -m pytest -v -p no:cacheprovider
```

The root `pytest.ini` sets `backend` as the import path and `backend/tests` as the test directory.

## Stop the local services

Stop the API with `Ctrl+C` in the terminal running Uvicorn. Stop the PostgreSQL container from the repository root with:

```powershell
docker compose down
```

This stops and removes the container while preserving the `postgres_data` named volume. The volume and its database data are removed only if you explicitly run `docker compose down -v`.

## Database documentation

See [docs/database.md](docs/database.md) for the current tables, relationships, constraints, indexes, and migration chain.
