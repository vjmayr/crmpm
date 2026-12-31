# CRMPM

A lightweight, single-user CRM & Project Management tool for freelancers and small consultancies. It tracks a deal from first contact through qualification, proposal, and offer — and when the offer is accepted, it hands the deal off into a structured project, automatically and atomically.

Stack: Python/Flask · SQLAlchemy (SQLite in dev, PostgreSQL-ready) · HTMX + Tailwind CSS. No frontend build pipeline, no custom JavaScript.

See `ARCHITECTURE.md` for the design blueprint (the single source of truth), `CLAUDE.md` for standing orders, and `DECISIONS.md` for the running decision log.

## Quickstart

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in SECRET_KEY, DATABASE_URL for production
flask db upgrade
flask create-user      # prompts for email/password (re-running resets the account)
flask run
```

Then log in at `http://localhost:5000/login`. The app is single-user by design (v1); `flask create-user` creates the one account or resets its password.

## The mental model

The app is two domains connected by exactly one bridge:

- **CRM** (`/crm/...`) — who you might work for: Organizations, People, Leads, Proposals, Estimations, Offers.
- **Projects** (`/projects/...`) — who you *do* work for: Customers, Projects, and a strict three-tier work breakdown (Section → Work Package → Task).

The two sides never touch each other directly. The only crossing is the **offer acceptance**: when you mark an offer as accepted, a service transaction promotes the lead's organization to a Customer (or reuses the existing one), creates a Project with the budget derived from the accepted estimation, and marks the Lead as WON — all or nothing.

A deal, end to end:

```text
Person ──promote──> Lead ──proposal──> ProposalVersion(s) + Estimation
                                              │
                                        create Offer ──send──> SENT
                                              │                  │
                                           accept             deny → revise → new version → new offer
                                              │
                              Customer + Project created, Lead = WON
                                              │
                            Sections → Work Packages → Tasks, budget tracking
```

## The workflow, step by step

### 1. Capture contacts (CRM → Organizations & People)

Start at **Organizations** (`/crm/organizations`) and **People** (`/crm/people`). An Organization is a company; a Person is a contact who may or may not belong to one (unplaced contacts are fine — you can attach them to an organization later, and you'll need to before an offer can be accepted).

Two fields on a Person drive everything downstream:

- **Qualification status** (`NEW → CONTACTED → QUALIFIED / DISQUALIFIED`) — your triage state, editable inline on the person's page. This is how you work through a raw contact list.
- **Permission to contact** — strict opt-in, defaults to *off*. Every contact-driven view in the app filters on this flag; a person without permission simply never appears in contactable lists. Flip it only when you actually have consent.

Note the deliberate separation: permission governs *outreach*, not *pipeline membership*. You can promote and track a qualified prospect whose permission is still pending.

### 2. Promote to a Lead

When a conversation gets real, hit **Promote to lead** on the person's page. A Person can be promoted exactly once — the Lead becomes the container for the whole deal. On the lead detail page (`/crm/leads/<id>`) you capture discovery: source, pain points, timeline, budget range, and free-form notes.

Lead status (`OPEN → PROPOSAL → OFFER_SENT → WON / LOST`) is **not directly editable** — the app moves it for you as the deal progresses. The one manual action is **Close lead** (→ LOST), which is always an explicit human decision; nothing in the system ever auto-loses a deal, not even a denied offer.

### 3. Write the proposal — in versions

From the lead, create a **Proposal**. A proposal is just a titled container; the actual content lives in **versions**, and versions are append-only: once written, a version is never edited or deleted. To change the pitch, you create version *n+1* (the "Revise" action, which can pre-fill from any earlier version you're viewing — useful for restoring an older direction).

This sounds bureaucratic but is the point: every offer you ever send binds to one frozen version, so you always know exactly what wording and price a client saw.

### 4. Price it — the Estimation

Each proposal version carries exactly one **Estimation**, with one of two pricing models:

- **FIXED** — a single fixed price. (No unit count; internal effort estimates are added on the project later.)
- **TIME_BASED** — a rate (hourly or daily), an estimated number of units, and optionally an **additional rate** for work beyond the estimate. That optional field is significant: it's what later makes the project's budget *hard* (see the mapping table below).

When you revise a proposal, the latest version's estimation is copied onto the new version as a starting point — you then edit the copy, and the old version keeps its pricing as part of its historical snapshot.

### 5. Send the Offer

From a version with an estimation, create an **Offer** (no estimation → no offer, the app enforces it). Offers walk a small state machine:

```text
DRAFT ──send──> SENT ──accept──> ACCEPTED   (terminal — fires the project handoff)
                  │
                  └───deny────>  DENIED     (terminal for this offer only)
```

- Only one open offer (DRAFT or SENT) per lead at a time — no parallel contradictory offers.
- **Sending** stamps `sent_at`, moves the lead to OFFER_SENT, and freezes the bound proposal version and estimation for good.
- **Denied** is not lost. The lead drops back to PROPOSAL for renegotiation: revise the proposal (new version, adjusted estimation), create a new offer, send again. Every denied offer stays on record — the offer history *is* the negotiation history.

### 6. Accept — the CRM → Projects handoff

Marking an offer **accepted** triggers the one cross-domain transaction:

1. The lead's person must belong to an Organization — if not, the app halts and prompts you to assign one first (nothing is created half-way).
2. The Organization is promoted to a **Customer**, or the existing Customer is reused (one Customer per Organization, ever).
3. A **Project** is created, budget derived from the accepted estimation:

   | Estimation on the accepted version | Resulting project budget |
   | --- | --- |
   | TIME_BASED **with** additional rate | **HARD**, bill-at-rate: `budget_hours` = estimated units (days × 8h), overage billed at the additional rate |
   | TIME_BASED **without** additional rate | **SOFT**: estimated units recorded as a reference figure |
   | FIXED | **SOFT**: no hours mapped; enter an internal cost-control estimate on the project later |

4. The lead becomes **WON**.

You're redirected straight to the new project. The lead page keeps a link to it forever.

### 7. Structure the project

On the project page (`/projects/<id>`), break the work down through the strict three-tier hierarchy:

- **Section** — a major chunk or phase.
- **Work Package** — a deliverable within a section, with an *estimated hours* figure (your planning estimate).
- **Task** — a concrete to-do within a work package: status (`TODO / IN_PROGRESS / DONE`) and optionally its own hour estimate.

There are no skip levels — a task always lives in a work package, a work package always in a section. Reordering is via up/down arrows; deletion is bottom-up only (you can't delete a section that still has work packages — structure holds estimates, and estimates shouldn't vanish with one click).

The project view rolls hours up at **two independent levels**: the sum of work-package estimates (top-down planning) and the sum of task estimates (bottom-up decomposition). They are deliberately never merged into one number — when they diverge, that's a signal your plan and your breakdown disagree, and unestimated items are counted separately so gaps are visible.

**Budget health** compares the budget against the *larger* of the two sums — the conservative read — and reports: no budget / within / near (>80%) / over.

On offer-linked projects the contract terms (budget type, overage policy, overage rate) are read-only — they record what was accepted. Hours are editable only where they're a planning figure, not a binding term.

You can also create Customers and Projects manually (`/projects/customers/new`, `/projects/new`) for internal or non-pipeline work; those have fully editable budgets. Project status (`ACTIVE / ON_HOLD / COMPLETED / ARCHIVED`) is managed from the project page.

### 8. Keep an eye on everything

- **Dashboard** (`/`) — the day-to-day home: lead funnel counts, offers in flight, contactable-people count, and a portfolio roll-up with budget health across active projects.
- **Pipeline board** (`/crm/pipeline`) — all open deals as columns per lead status. Strictly read-only: it's a window, not a control surface (status changes happen only through the real actions — send, deny, accept, close). WON/LOST columns are hidden by default (`?show_closed=1` shows them); funnel tiles on the dashboard deep-link to single columns.
- **Projects list** (`/projects/`) — every project with its health badge.

Proposals and offers have no standalone list pages by design — you reach them through their lead, which is where their context lives.

## Guarantees the app enforces

These aren't conventions — the service layer and test suite enforce them, and the UI never offers an illegal action:

- Contact lists include only people with explicit permission to contact.
- One Lead per Person; one Customer per Organization; at most one open Offer per Lead.
- Proposal versions are immutable; each has exactly one estimation; a version bound to a sent offer is frozen entirely.
- An offer can't be sent without pricing; ACCEPTED and DENIED are terminal.
- Offer acceptance is atomic — Customer, Project, and WON status happen together or not at all.
- A lead never becomes LOST except by your explicit action.
- All money and hours are `Decimal` — no float rounding, ever.

## Development

```bash
pytest                 # full suite; tests mirror app structure (tests/crm, tests/projects, tests/services)
flask db migrate -m "" # schema changes go through Alembic, always
```

- Blueprints: `core` (auth, dashboard), `crm`, `projects`. Templates live at the repo root (`templates/<blueprint>/...`), HTMX endpoints return partials from `templates/<blueprint>/partials/`.
- Lead and Offer status transitions live exclusively in service functions (`app/crm/services.py`, `app/services/offer_acceptance.py`) — never assign status fields directly.
- SQLite in dev; write PostgreSQL-compatible code. Note: no Postgres driver is installed yet — one must be added (and approved) before a production deploy.
- v2 roadmap (do not build early): time entries against tasks, runtime budget guard (block or bill-at-rate on overage), variance views. The schema is already prepared for it.
