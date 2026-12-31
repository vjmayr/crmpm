"""CSV export and import for people and organizations.

An import is read twice: once for the preview and again when it is confirmed.
"""
import csv
import io
from dataclasses import dataclass, field

from app.core.forms import EMAIL_REGEX
from app.crm.models import Campaign, Organization, Person
from app.crm.services import campaign_by_name, find_duplicate, make_code, organization_by_name
from app.extensions import db
from app.privacy.services import find_blocked, normalize_phone

PEOPLE_COLUMNS = [
    "name", "job_title", "email", "phone", "linkedin_url", "organization", "notes",
]  # fmt: skip
ORGANIZATION_COLUMNS = ["code", "name", "address", "website", "notes"]

# Other spellings, including German files and LinkedIn's contact export.
ALIASES = {
    "full name": "name", "vollständiger name": "name",
    "first name": "first_name", "vorname": "first_name",
    "last name": "last_name", "nachname": "last_name", "surname": "last_name",
    "e-mail": "email", "email address": "email", "e-mail-adresse": "email", "mail": "email",
    "telefon": "phone", "telefonnummer": "phone", "phone number": "phone", "mobil": "phone",
    "position": "job_title", "job title": "job_title", "title": "job_title", "role": "job_title",
    "rolle": "job_title", "funktion": "job_title",
    "url": "linkedin_url", "linkedin": "linkedin_url", "profile url": "linkedin_url",
    "company": "organization", "firma": "organization", "unternehmen": "organization",
    "organisation": "organization",
    "kampagne": "campaign",
    "notizen": "notes", "notiz": "notes", "note": "notes",
    "kürzel": "code", "adresse": "address", "webseite": "website", "web": "website",
}  # fmt: skip
KNOWN = {*PEOPLE_COLUMNS, *ORGANIZATION_COLUMNS, "first_name", "last_name", "campaign"}


class CsvError(Exception):
    """The message is shown to the user."""


@dataclass
class Row:
    line: int
    values: dict
    status: str  # "new" or "skip"
    note: str = ""


@dataclass
class Preview:
    rows: list
    ignored_columns: list = field(default_factory=list)

    @property
    def new(self):
        return [r for r in self.rows if r.status == "new"]


# --- Export ----------------------------------------------------------------


def _safe(value):
    """Keep spreadsheets from running a cell as a formula; phone numbers are fine."""
    value = str(value or "")
    if value[:1] in ("=", "+", "-", "@", "\t", "\r") and not (
        value[0] == "+" and value[1:].replace(" ", "").isdigit()
    ):
        return "'" + value
    return value


def _write(columns, rows):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(columns)
    writer.writerows([_safe(v) for v in row] for row in rows)
    return out.getvalue().encode("utf-8-sig")  # the BOM makes Excel read umlauts


def export_people():
    people = Person.query.order_by(Person.name).all()
    return _write(
        PEOPLE_COLUMNS + ["source", "campaign", "do_not_contact"],
        [
            [
                p.name, p.job_title, p.email, p.phone, p.linkedin_url,
                p.organization.name if p.organization else "", p.notes,
                p.source.value, p.campaign.name if p.campaign else "",
                "yes" if p.do_not_contact else "no",
            ]
            for p in people
        ],
    )  # fmt: skip


def export_organizations():
    organizations = Organization.query.order_by(Organization.name).all()
    return _write(
        ORGANIZATION_COLUMNS, [[getattr(o, c) for c in ORGANIZATION_COLUMNS] for o in organizations]
    )


# --- Import ----------------------------------------------------------------


def decode(data):
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvError("This file can't be read as text. Save it as CSV (UTF-8) and try again.")


def _column(header):
    name = header.strip().lower()
    name = ALIASES.get(name, name.replace(" ", "_"))
    return name if name in KNOWN else None


def _read(text):
    """Yield (line number, {column: value}); also return the unknown columns."""
    lines = text.splitlines(keepends=True)
    # LinkedIn puts a few lines of notes above the header.
    for start, line in enumerate(lines[:15]):
        delimiter = max(";,\t", key=line.count)
        headers = next(csv.reader([line], delimiter=delimiter), [])
        columns = [_column(h) for h in headers]
        if {"name", "last_name", "first_name"} & set(columns):
            break
    else:
        raise CsvError("No header row found. The file needs at least a “name” column.")
    reader = csv.reader(io.StringIO("".join(lines[start + 1 :])), delimiter=delimiter)
    rows = []
    try:
        for cells in reader:
            values = {c: v.strip() for c, v in zip(columns, cells) if c}
            values = {
                c: v[1:] if v[:1] == "'" and v[1:2] in "=+-@" else v for c, v in values.items()
            }
            if any(values.values()):
                rows.append((start + 1 + reader.line_num, values))
    except csv.Error as error:
        raise CsvError(f"The file is not valid CSV: {error}") from error
    return rows, [h for h, c in zip(headers, columns) if not c and h.strip()]


LIMITS = {"name": 255, "job_title": 255, "email": 255, "phone": 50, "linkedin_url": 255,
          "organization": 255, "website": 255, "code": 20, "campaign": 255}  # fmt: skip


def _too_long(values):
    column = next((c for c, n in LIMITS.items() if len(values.get(c, "")) > n), None)
    return f"“{column}” is longer than {LIMITS[column]} characters" if column else None


def preview_people(text):
    parsed, ignored = _read(text)
    rows, seen = [], set()
    for line, values in parsed:
        if not values.get("name"):
            values["name"] = " ".join(
                v for v in (values.get("first_name"), values.get("last_name")) if v
            )
        email, phone = values.get("email", ""), values.get("phone", "")
        keys = {k for k in (email.lower(), normalize_phone(phone)) if k}
        note = None
        if not values["name"]:
            note = "No name"
        elif email and not EMAIL_REGEX.match(email):
            note = "The email address is not valid"
        elif _too_long(values):
            note = _too_long(values)
        elif find_blocked(email, phone):
            note = "On the blocklist"
        elif keys & seen:
            note = "Appears twice in this file"
        elif duplicate := find_duplicate(email, phone):
            note = f"Already here as {duplicate.name}"
        seen |= keys
        rows.append(Row(line, values, "skip" if note else "new", note or ""))
    return Preview(rows, ignored)


def import_people(text, source, source_detail, obtained_on, campaign):
    """A campaign named in the file wins over `campaign`, the one chosen for all."""
    new = preview_people(text).new
    for row in new:
        v = row.values
        organization = None
        if v.get("organization"):
            organization = organization_by_name(v["organization"]) or _add_organization(
                {"name": v["organization"]}
            )
        own_campaign = None
        if v.get("campaign"):
            own_campaign = campaign_by_name(v["campaign"])
            if own_campaign is None:
                own_campaign = Campaign(name=v["campaign"])
                db.session.add(own_campaign)
                db.session.flush()
        db.session.add(
            Person(
                name=v["name"],
                job_title=v.get("job_title", ""),
                email=v.get("email", ""),
                phone=v.get("phone", ""),
                linkedin_url=v.get("linkedin_url", ""),
                notes=v.get("notes", ""),
                organization=organization,
                campaign=own_campaign or campaign,
                source=source,
                source_detail=source_detail,
                obtained_on=obtained_on,
            )
        )
    db.session.commit()
    return len(new)


def preview_organizations(text):
    parsed, ignored = _read(text)
    rows, names, codes = [], set(), set()
    for line, values in parsed:
        name, code = values.get("name", ""), values.get("code", "").upper()
        note = None
        if not name:
            note = "No name"
        elif _too_long(values):
            note = _too_long(values)
        elif name.lower() in names or (code and code in codes):
            note = "Appears twice in this file"
        elif organization_by_name(name):
            note = "Already here"
        elif code and Organization.query.filter_by(code=code).first():
            note = f"The code {code} is already taken"
        names.add(name.lower())
        codes.add(code)
        rows.append(Row(line, values, "skip" if note else "new", note or ""))
    return Preview(rows, ignored)


def _add_organization(values, reserved=()):
    organization = Organization(
        name=values["name"],
        code=values.get("code", "").upper() or make_code(values["name"], reserved),
        address=values.get("address", ""),
        website=values.get("website", ""),
        notes=values.get("notes", ""),
    )
    db.session.add(organization)
    db.session.flush()
    return organization


def import_organizations(text):
    new = preview_organizations(text).new
    # Codes given in the file win over generated ones further up.
    reserved = {r.values["code"].upper() for r in new if r.values.get("code")}
    for row in new:
        _add_organization(row.values, reserved)
    db.session.commit()
    return len(new)
