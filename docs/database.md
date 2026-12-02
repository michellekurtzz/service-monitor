# Initial Database Design

## 1. Database overview

This document describes the relational model for the initial Service Monitor application. It has four tables: `users`, `services`, `service_checks`, and `incidents`. The model uses PostgreSQL primary keys and foreign keys to represent ownership and history. The four SQLAlchemy models have been implemented, and the initial Alembic migration has been generated and applied. The local PostgreSQL database contains the four application tables.

All identifiers use PostgreSQL `INTEGER` identity columns. All date and time fields use `TIMESTAMPTZ` and represent UTC instants. Creation timestamps default to `CURRENT_TIMESTAMP`. The application should use timezone-aware values and keep its clock behavior consistent with UTC.

## 2. Tables and fields

### `users`

Stores registered application users.

| Field | PostgreSQL type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Primary key; generated identity. |
| `name` | `VARCHAR(100)` | Required display name. |
| `email` | `VARCHAR(254)` | Required and unique. The application should normalize email addresses, for example by trimming whitespace and storing lowercase values, before insertion. |
| `password_hash` | `VARCHAR(255)` | Required password hash; store a password hash such as an Argon2id encoded hash, never a plaintext password. |
| `created_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |

### `services`

Stores services registered by users. Each row belongs to exactly one user.

| Field | PostgreSQL type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Primary key; generated identity. |
| `user_id` | `INTEGER` | Required foreign key to `users.id`; indexed. Deleting the user cascades to this service. |
| `name` | `VARCHAR(150)` | Required service name. |
| `url` | `TEXT` | Required URL. Validate the URL in the application before saving it. |
| `description` | `TEXT` | Optional description; `NULL` when omitted. |
| `created_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |
| `updated_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP` on insertion and is updated by the application when service information changes. No database trigger is needed. |

### `service_checks`

Stores the history of manual availability checks. Each row belongs to exactly one service.

| Field | PostgreSQL type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Primary key; generated identity. |
| `service_id` | `INTEGER` | Required foreign key to `services.id`. Deleting the service cascades to its checks. |
| `is_available` | `BOOLEAN` | Required result of the check. |
| `status_code` | `SMALLINT` | Optional HTTP status code. It is `NULL` if no HTTP response was received; when present, it should be in the range 100–599. |
| `response_time_ms` | `INTEGER` | Optional response time in milliseconds; when present, it must be zero or greater. |
| `error_message` | `TEXT` | Optional concise description of a request failure. |
| `checked_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |

### `incidents`

Stores incidents associated with services. Each row belongs to exactly one service.

| Field | PostgreSQL type | Constraints and purpose |
| --- | --- | --- |
| `id` | `INTEGER` | Primary key; generated identity. |
| `service_id` | `INTEGER` | Required foreign key to `services.id`. Deleting the service cascades to its incidents. |
| `title` | `VARCHAR(200)` | Required incident title. |
| `description` | `TEXT` | Optional incident details; `NULL` when omitted. |
| `status` | `VARCHAR(20)` | Required; defaults to `open`. The initial status values are `open` and `resolved`. |
| `opened_at` | `TIMESTAMPTZ` | Required; defaults to `CURRENT_TIMESTAMP`. |
| `resolved_at` | `TIMESTAMPTZ` | Optional; set when the incident is resolved and otherwise `NULL`. |

## 3. Relationships

- One user can own zero or more services. Each service belongs to exactly one user.
- One service can have zero or more check records. Each check belongs to exactly one service.
- One service can have zero or more incidents. Each incident belongs to exactly one service.

## 4. Entity relationship diagram

```mermaid
erDiagram
    USERS ||--o{ SERVICES : owns
    SERVICES ||--o{ SERVICE_CHECKS : has
    SERVICES ||--o{ INCIDENTS : has

    USERS {
        integer id PK
        varchar name
        varchar email UK
        varchar password_hash
        timestamptz created_at
    }
    SERVICES {
        integer id PK
        integer user_id FK
        varchar name
        text url
        text description
        timestamptz created_at
        timestamptz updated_at
    }
    SERVICE_CHECKS {
        integer id PK
        integer service_id FK
        boolean is_available
        smallint status_code
        integer response_time_ms
        text error_message
        timestamptz checked_at
    }
    INCIDENTS {
        integer id PK
        integer service_id FK
        varchar title
        text description
        varchar status
        timestamptz opened_at
        timestamptz resolved_at
    }
```

## 5. Constraints and indexes

- Each table has a generated `id` primary key.
- `users.email` is `NOT NULL` and has a unique constraint. PostgreSQL's unique constraint also provides an index for email lookups. Application-side normalization makes case variants consistent before this constraint is applied.
- Required fields are `NOT NULL`; optional descriptions, response details, and `resolved_at` may be `NULL`.
- Add an index on `services.user_id` for listing a user's services. PostgreSQL does not automatically index referencing foreign key columns.
- Add a composite index on `service_checks (service_id, checked_at DESC)` for recent check history. It also supports lookups by `service_id`, so no separate index on that column is needed.
- Add a composite index on `incidents (service_id, opened_at DESC)` for recent incidents. It also supports lookups by `service_id`, so no separate index on that column is needed.
- Check constraints should limit non-null `status_code` values to 100–599, require non-null `response_time_ms` values to be zero or greater, and restrict `incidents.status` to `open` or `resolved`. Another incident check constraint enforces status and resolution timestamp consistency:

  ```sql
  CHECK (
      (status = 'open' AND resolved_at IS NULL)
      OR (status = 'resolved' AND resolved_at IS NOT NULL)
  )
  ```
- The foreign key from `services.user_id` to `users.id` uses `ON DELETE CASCADE`. The foreign keys from `service_checks.service_id` and `incidents.service_id` to `services.id` also use `ON DELETE CASCADE`. Deleting a service permanently deletes its associated check history and incidents. Deleting a user permanently deletes their services and all associated checks and incidents. This design uses hard deletion and does not retain dependent history.
- `TIMESTAMPTZ` stores timezone-aware instants; PostgreSQL normalizes them internally. Use UTC in the application and render timestamps in the user's local timezone only at the presentation layer.

## 6. Basic business rules

- A user can read or modify only services they own. The API must scope service and related-record queries by the authenticated user's ID; the foreign key alone does not enforce user authorization.
- Each manual check creates one `service_checks` row. HTTP responses from 200 through 399 are considered available; responses from 400 through 599, connection failures, and timeouts are considered unavailable. Do not automatically follow redirects. Store the response status code whenever an HTTP response is received; it is `NULL` when no response is received. Record an error description for request failures.
- A failed check creates an incident with status `open` if that service does not already have an open incident. Further failed checks are still recorded, but do not create another open incident for that service. The initial implementation enforces this rule in application logic only. Simultaneous requests can both observe that no open incident exists and create duplicates; this is a known concurrency limitation.
- A successful check does not resolve an incident automatically. Resolution is an explicit update: set status to `resolved` and set `resolved_at`. If reopened, set status to `open` and clear `resolved_at`; a database check constraint enforces this status and timestamp consistency.
- The application updates `services.updated_at` when service details change. Other timestamps are assigned when their corresponding records are created or resolved.

## Implementation note

The one-open-incident-per-service rule has a concurrency limitation because it is enforced only in application logic. The initial design intentionally does not add a partial unique index, triggers, locks, or additional infrastructure.
