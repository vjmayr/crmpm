# CRM

A slim CRM that runs on your own computer. Step 1 covers people, organizations, campaigns and privacy.
Deals, offers, projects and time bookings follow; see [ARCHITECTURE.md](ARCHITECTURE.md).

## Set up once

You need Python 3.10 or newer.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
flask db upgrade
flask create-user
```

`flask create-user` asks for the email and password you will log in with. Run it again with the same email
to reset the password. No `.env` file is needed.

## Every day

```bash
source venv/bin/activate
flask run --port 5001
```

Open http://127.0.0.1:5001. Press Ctrl+C in the terminal to stop.
After getting a new version, run `pip install -r requirements.txt` and `flask db upgrade` first.

## How it works

- **Today** lists what needs you: next steps, privacy requests, people to inform, and people flagged for review.
- **A person's page** starts with what to do next. Log a contact and plan the next step in one form.
- **Import and export** reads and writes CSV. You always see a preview before anything is added.
- **Nothing is erased automatically.** People are flagged after a number of days without activity
  (Privacy page). You then keep them with a reason and a new date, or erase them.

## Your data and backups

Everything is in the `instance` folder, which git ignores:

| File | Holds |
|---|---|
| `crm.db` | All records |
| `secret_key` | Protects your login |
| `blocklist_key` | Needed to recognize people on the blocklist |
| `erasure_log.csv` | Random IDs of erased people |

Back up the whole folder. To restore a backup, replace only `crm.db` and keep the current
`erasure_log.csv`: the Today page then tells you if erased people came back.
Blocklist entries added since the backup are lost if the person was also added after it. Turn on disk encryption
(FileVault on a Mac), because the files themselves are not encrypted.

The app supports privacy compliance but does not guarantee it, and it gives no legal advice.

## Tests

```bash
python -m pytest
```
