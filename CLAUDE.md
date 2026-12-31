# CLAUDE.md — Standing Orders

Slim CRM for a responsible AI consulting and development business. Single developer, token-conscious workflow.
**`ARCHITECTURE.md` is the single source of truth. Read it before any task. Do not duplicate its content here.**

## Non-negotiable rules

1. **Invariants are law.** Never write or modify code that violates the invariants in `ARCHITECTURE.md`. If a requested change would violate one, stop and say so instead of implementing.
2. **Scope discipline.** Implement only what the current build step in `ARCHITECTURE.md` specifies. No speculative features, no "while we're at it" additions.
3. **Test-first for critical logic.** Privacy, offers and the step from a won deal to a project: write pytest tests from the invariants *before* implementation. Do not stop until the suite is green.
4. **Privacy seam.** Flags, permissions, requests, erasure and the blocklist change only through `app/privacy/services.py`.
5. **Dependencies.** Ask before adding any new package. Current approved set: Flask, SQLAlchemy, Alembic (Flask-Migrate), Flask-Login, Flask-WTF, pytest, python-dotenv.
6. **Frontend.** HTMX partials over custom JavaScript, always. Tailwind utility classes only — no custom CSS files unless unavoidable. No frontend build pipeline. Tailwind and HTMX are served from `app/static/`, never from a CDN.
7. **State transitions.** Deal and offer status (from step 2) are changed ONLY by service-layer functions, never by direct field assignment in routes or templates.
8. **Database.** All schema changes go through Alembic migrations. SQLite in dev, but write PostgreSQL-compatible code (no SQLite-only features). Use `Decimal`/`Numeric` for all money and hours — never floats.

## Conventions

- Blueprints: `core`, `crm`, `privacy`. Templates namespaced per blueprint (`templates/crm/...`).
- HTMX endpoints return partials from `templates/<blueprint>/partials/`.
- Enums: Python `enum.Enum` classes stored as strings (PostgreSQL-friendly, readable in DB).
- Timestamps: UTC, timezone-aware.
- Tests mirror app structure: `tests/crm/`, `tests/privacy/`.
- Commits: one logical change per commit.
- Contactable lists: only via `Person.contactable(channel)` — never filter permissions directly. `Organization.people` is an unfiltered roster; never use it to drive contact actions.

## Decision log

- If a session ends with any decision that deviates from or extends `ARCHITECTURE.md`, append one line to `DECISIONS.md`: date, decision, reason. Never silently diverge from it.
