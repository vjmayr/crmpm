# Architecture

A slim CRM for one person's consulting and development business. It runs locally.
Stack: Python, Flask, SQLAlchemy on SQLite, HTMX, Tailwind. The reasons behind the design are in the
[blueprint](https://claude.ai/artifact/EwtPGHWpKnubNzCPCWbyEJ).

## Core idea

A person keeps one record for life. Each sales opportunity is its own record, a **deal**, and only deals
move through stages. Prospect, lead and customer are derived from the deals, never typed in.

## Build steps

Build only the current step. The next one starts when the last one has been used with real data.

| Step | Scope | State |
|---|---|---|
| 1 | People, organizations, campaigns, permissions, flags, erasure, blocklist, their CSV files | built |
| 2 | Deals and offers: stages, next steps, file upload or a note, rate cards, ongoing fees | next |
| 3 | Projects from won deals, with a fixed copy of the contracted rates and estimates | later |
| 4 | Project export, time booking import, estimate against actual | later |

Left out on purpose: tasks and work packages, writing proposals in the app, lead scoring or any other
automated rating of people, sending email, invoices, several users.

## Modules

| Module | Holds |
|---|---|
| `app/core` | Login, the Today page, dates |
| `app/crm` | Organization, Campaign, Person, Permission; CSV files |
| `app/privacy` | Flags, requests, erasure, blocklist; `overview.py` works out what needs attention |

## Invariants

1. Nothing is erased automatically. Time only ever flags; `privacy.services.erase()` runs on a click.
2. Flag and keep fields, permissions and requests change only through `app/privacy/services.py`.
3. Keeping a flagged person needs a reason and a future review date. An open erasure request blocks it.
4. Every person has a source and a date their data was obtained.
5. An allowed channel needs a note on how permission was given.
6. Lists of people to contact come only from `Person.contactable(channel)`, which must agree with
   `Person.may_contact(channel)`.
7. The blocklist holds no name and no readable contact data, only keyed hashes. The key is
   `instance/blocklist_key`; without it, existing entries recognize nobody.
8. Every way of adding a person or changing their address checks the blocklist.
9. Each erasure is logged by random ID in `instance/erasure_log.csv`, outside the database, so that
   restoring an old database is noticed.
10. `Person.uid` is never reused.
11. The pages load nothing from other servers.
12. A data copy (`data_copy()`) lists every personal field. Extend it, and `erase()`, with every new one.

From step 2: with a won deal, erasure keeps the deal and its contract and blanks the other personal fields.
Prospects and leads then get separate review terms, and customers are never flagged for inactivity.
