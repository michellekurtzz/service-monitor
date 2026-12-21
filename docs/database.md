# Database

Service Monitor currently defines four PostgreSQL tables: `users`, `services`, `service_checks`, and `incidents`. SQLAlchemy models are in `backend/app/models/`; the schema is created and updated by the checked-in Alembic revisions in `backend/alembic/versions/`.

## Tables

### `users`

Stores registered user accounts that own services. Registration and login are provided by the authentication API; passwords are stored only as hashes.

| Column | Type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Generated primary key. |
| `name` | `VARCHAR(100)` | Required display name. |
| `email` | `VARCHAR(254)` | Required and unique. |
| `password_hash` | `VARCHAR(255)` | Required password hash; never returned by the API. |
| `created_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |

### `services`

Each service belongs to one user. `is_active` controls automatic monitoring; it does not represent the service's current availability. Inactive services remain stored but are omitted from monitoring sweeps.

| Column | Type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Generated primary key. |
| `user_id` | `INTEGER` | Required foreign key to `users.id`, with `ON DELETE CASCADE`. |
| `name` | `VARCHAR(150)` | Required service name. |
| `url` | `TEXT` | Required URL. |
| `description` | `TEXT` | Optional description. |
| `is_active` | `BOOLEAN` | Required; defaults to `TRUE`. Added by the second Alembic revision. |
| `created_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |
| `updated_at` | `TIMESTAMPTZ` | Required; defaults on insert and is updated by SQLAlchemy when the row changes. |

### `service_checks`

Stores the result and timing of availability checks. The automatic monitoring sweep attempts one record for each active service it checks. An owned service can also be checked immediately through `POST /services/{service_id}/checks`, even when `is_active` is false; a manual check does not change that setting. Both automatic and manual checks use the same result format and history. The history API is `GET /services/{service_id}/checks`; it returns a service's checks newest first with optional availability and timezone-aware date filters, plus limit/offset pagination.

| Column | Type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Generated primary key. |
| `service_id` | `INTEGER` | Required foreign key to `services.id`, with `ON DELETE CASCADE`. |
| `is_available` | `BOOLEAN` | Required result; HTTP status codes 200–399 count as available. |
| `status_code` | `SMALLINT` | Optional; `NULL` when no HTTP response was received, otherwise constrained to 100–599. |
| `response_time_ms` | `INTEGER` | Optional; when present, constrained to zero or greater. Measures time through receipt of response headers; the response body is not downloaded. |
| `error_message` | `TEXT` | Optional concise description of an unavailable result. |
| `checked_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |

The monitoring engine uses a configured request timeout and does not follow redirects. A timeout, connection failure, invalid URL, or other request failure that receives no HTTP response is stored as unavailable without a status code when that result can be persisted. An HTTP response with an error status is stored as unavailable with its status code. A failed database write is logged and isolated so the sweep can continue with other services.

### `incidents`

Stores incident records associated with services. Automatic and manual service checks share the incident lifecycle: the first unavailable check opens an incident, further unavailable checks leave it open, and an available check resolves it. A later outage creates a new incident. Incident history is available for one owned service through `GET /services/{service_id}/incidents`.

| Column | Type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Generated primary key. |
| `service_id` | `INTEGER` | Required foreign key to `services.id`, with `ON DELETE CASCADE`. |
| `title` | `VARCHAR(200)` | Required title. |
| `description` | `TEXT` | Optional details. |
| `status` | `VARCHAR(20)` | Required; defaults to `open`, and constrained to `open` or `resolved`. |
| `opened_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |
| `resolved_at` | `TIMESTAMPTZ` | Optional; required for resolved incidents and `NULL` for open incidents. |

The check timestamp is used for `opened_at` and `resolved_at`. Incident duration is derived from those timestamps and is not stored.

## Relationships

- One user can own many services; each service belongs to one user.
- One service can have many check records and many incidents.
- Deleting a user cascades through its services, checks, and incidents. Deleting a service cascades to its checks and incidents.

```mermaid
erDiagram
    USERS ||--o{ SERVICES : owns
    SERVICES ||--o{ SERVICE_CHECKS : has
    SERVICES ||--o{ INCIDENTS : has
```

## Constraints and indexes

- All tables use generated integer primary keys.
- `users.email` has a unique constraint (`uq_users_email`).
- `services.user_id` has the `ix_services_user_id` index.
- `service_checks` has the descending composite index `ix_service_checks_service_checked_at` on `(service_id, checked_at)` for recent history queries.
- `incidents` has the descending composite index `ix_incidents_service_opened_at` on `(service_id, opened_at)`.
- `incidents` has the partial unique index `uq_incidents_one_open_per_service` on `service_id` for rows where `status = 'open'`; resolved history can contain multiple incidents per service.
- `service_checks` constrains non-null `status_code` to 100–599 and non-null `response_time_ms` to zero or greater.
- `incidents.status` is limited to `open` and `resolved`. `ck_incidents_resolution_consistency` requires an open incident to have no `resolved_at`, and a resolved incident to have one.
- Service, check, and incident foreign keys use `ON DELETE CASCADE` as described above.
- Date/time columns use timezone-aware `TIMESTAMPTZ`; database defaults use `CURRENT_TIMESTAMP`.

## Alembic migration state

The repository contains this linear migration chain:

1. `85ffdd88661e` (`create_initial_tables`) creates `users`, `services`, `service_checks`, and `incidents`, including their initial constraints and indexes.
2. `6a1f4cc09e27` (`add_service_is_active`) adds the non-null `services.is_active` column with a `TRUE` default.
3. `a32f9c7d1e84` (`add_unique_open_incident_per_service`) adds the partial unique index that allows at most one open incident per service. This is the current repository head. The revision checks for duplicate open incidents first and aborts with an error if it finds any; it does not delete or rewrite incident rows.

Apply all repository migrations from the project root with:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
```

To inspect which revision a particular configured database has applied:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini current
```

`upgrade head` brings that database to the checked-in head. The revision shown by `current` depends on the database being inspected.

## Ownership and monitoring behavior

`POST /auth/register` creates an account and `POST /auth/login` issues a short-lived Bearer access token. All service API endpoints require that token. The authenticated user is loaded from `users`; service creation uses that persisted user's ID, and the client cannot choose the owner. Listing, retrieval, updates, deletion, manual checks, and history queries are restricted to services owned by that user. A missing or unowned service returns `404`.

No ownership migration or data transfer is performed by the authentication integration. Existing service rows remain associated with their current `services.user_id`; access follows the corresponding persisted user account. Incident history optionally filters by `status` (`open` or `resolved`), defaults to 50 records, accepts page sizes from 1 to 100, and supports a nonnegative offset. Invalid filter or pagination values return `422`. Results are ordered by `opened_at DESC, id DESC`, with no total-count query. Manual checks run immediately and return `201` when the result is persisted. A destination HTTP error, timeout, connection failure, or rejected SSRF destination is recorded as an unavailable check; it does not by itself cause an API error. A failure to persist the result is an internal API error.

The FastAPI application starts a process-local scheduler during lifespan startup. At the configured interval, the monitoring engine selects all rows where `services.is_active` is true, regardless of owner, checks them, and attempts to persist a `service_checks` row for each result. The scheduler does not use HTTP authentication. `MONITORING_INTERVAL_SECONDS` defaults to 60 seconds. The database has no separate scheduler or job table; schedule state exists only in the running application process.


### Check and incident transaction behavior

For each persisted check, the service layer locks the service row, inserts the check, applies the matching incident transition, and commits those changes in one SQLAlchemy transaction. On a persistence error the transaction is rolled back. Scheduled sweeps isolate persistence errors per service so later checks can continue. The lock serializes check-driven incident transitions on PostgreSQL; the partial unique index `uq_incidents_one_open_per_service` is a database backstop against multiple open incidents.

### Destination validation and connection pinning

Before a monitoring request, the service resolves a hostname synchronously and rejects it if resolution fails, returns no addresses, or any returned address is not globally routable. It then places one validated numeric address in the HTTPX2 request URL. The original URL authority is sent in the `Host` header; for an HTTPS hostname URL, the original hostname is supplied as the `sni_hostname` request extension. TLS verification remains enabled, redirects are disabled, and each check creates and closes its own HTTP client. A numeric request URL avoids a hostname-based fallback at the HTTP request layer. DNS resolution still has no independent hard deadline and is outside the configured HTTP request timeout. Request construction is covered with MockTransport tests; those tests do not verify a real TCP connection. HTTPX2 uses its default `trust_env=True` setting in the monitoring client, so configured proxy environment variables may route the socket through a proxy; the security tests do not cover that path.
