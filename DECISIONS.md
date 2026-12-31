# Decision Log

The log of the first app is in the git history, up to commit 91398c1.

- 2026-12-31: The app was rebuilt from scratch on a new data model. Reason: the first version did not fit the real business (usability, import and export, overview, guidance through the funnel, deletion).
- 2026-12-31: The new app uses `instance/crm.db`, and `CRM_DATABASE_URL` instead of `DATABASE_URL`. Reason: an old `dev.db` or an old `.env` must neither break the new app nor be changed by it.
- 2026-12-31: Tailwind (`@tailwindcss/browser` 4.3.5, MIT) and htmx (2.0.11, 0BSD) are copied into `app/static/`. Reason: the pages work offline and tell no other server when the app is used.
- 2026-12-31: A next step can be planned on a person, not only on a deal. Reason: prospects without a deal need guidance too.
- 2026-12-31: People can be exported as CSV as well, and people and organizations can be imported. Reason: import and export was a gap in the first version, and the CSV files should cover organizations, projects and people.
- 2026-12-31: Someone who objects to contact is marked "do not contact" and flagged, not erased. Reason: only the user erases.
- 2026-12-31: SQLite runs with `secure_delete`. Reason: erased rows would otherwise stay readable in the file. Other databases ignore this.
- 2026-12-31: Phone numbers without a country prefix count as German when compared with the blocklist or for duplicates. Reason: "0170 …" and "+49 170 …" are the same number.
- 2026-12-31: The people import reads a `campaign` column and creates campaigns that don't exist yet. Reason: the export already writes it, and one file can hold people from several campaigns.
