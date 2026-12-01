# Service Monitor

## Project Overview

Service Monitor is a study project developed to practice full-stack software development. The planned application will let users register services, check their availability manually, review check history, and manage incidents related to service failures.

## Purpose and Learning Objectives

The project provides practical experience with frontend and backend communication, relational database design, REST APIs, basic authentication and authorization, data validation, application organization, automated testing, and a Git and Docker development workflow.

## Planned Features

The following features are planned and have not yet been implemented:

- User registration, login, password hashing, and protected API endpoints.
- Service creation, listing, details, editing, and deletion, with records restricted to their owners.
- Manual HTTP availability checks that record the result, status code, response time, and timestamp, with recent check history.
- Incidents associated with failed checks, including status updates and resolution records.
- A dashboard showing service counts and status, plus recent incidents.

Automated monitoring schedules, notifications, and complex reporting are outside the initial scope.

## Technology Stack

- **Frontend:** React, Vite, TypeScript, CSS
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy
- **Database:** PostgreSQL, Alembic
- **Development tools:** Docker Compose, Git, GitHub, Pytest

## Architecture Overview

The application will use a separate frontend and backend, with the backend organized as a modular monolith.

The frontend will handle the user interface and communication with the API. The backend will manage API endpoints, authentication, business logic, and database access. PostgreSQL will be used for data persistence.

Backend modules will be organized around `api`, `core`, `database`, `models`, `schemas`, and `services`. Frontend modules will use `pages`, `components`, `services`, `hooks`, `types`, and `styles` as needed.

The structure is intended to remain straightforward and avoid unnecessary abstractions.

## Repository Structure

The initial directory structure is in place. Application source code has not been created yet.

```text
frontend/
└── src/
    ├── components/
    ├── hooks/
    ├── pages/
    ├── services/
    ├── styles/
    └── types/

backend/
├── app/
│   ├── api/
│   │   └── routes/
│   ├── core/
│   ├── database/
│   ├── models/
│   ├── schemas/
│   └── services/
├── alembic/
└── tests/

database/
└── scripts/

docs/
```

## Project Status

The initial documentation and directory structure are in place. Application development has not started, and the features above are planned rather than implemented.
