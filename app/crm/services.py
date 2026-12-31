import re

from app.core.clock import today
from app.crm.models import Campaign, Organization, Person
from app.extensions import db
from app.privacy.services import find_blocked, normalize_phone


class BlockedError(Exception):
    """The email or phone number is on the blocklist."""


def make_code(name, taken=()):
    """A short, unique code for the CSV files: "Beispiel GmbH" -> "BEISPIEL"."""
    plain = name.upper().translate(str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"}))
    words = re.findall(r"[A-Z0-9]+", plain)
    base = (words[0] if words else "ORG")[:12]
    code, n = base, 2
    while code in taken or Organization.query.filter_by(code=code).first():
        code, n = f"{base}-{n}", n + 1
    return code


def _by_name(model, name):
    # Compared in Python: SQLite's lower() leaves "Ö" as it is, so "Öko" would not match "öko".
    name = name.strip().lower()
    return next((row for row in model.query if row.name.lower() == name), None)


def organization_by_name(name):
    return _by_name(Organization, name)


def campaign_by_name(name):
    return _by_name(Campaign, name)


def find_duplicate(email, phone, exclude=None):
    """Someone already here with the same email or phone number."""
    email, phone = (email or "").strip().lower(), normalize_phone(phone or "")
    if not email and not phone:
        return None
    for person in Person.query.all():
        if person is exclude:
            continue
        if email and person.email.lower() == email:
            return person
        if phone and normalize_phone(person.phone) == phone:
            return person
    return None


def save_person(person, contacted_me=False):
    """Add or update. A blocklisted address is refused unless they came back themselves."""
    blocked = None
    if db.inspect(person).transient or _contact_changed(person):
        with db.session.no_autoflush:
            blocked = find_blocked(person.email, person.phone)
    if blocked and not contacted_me:
        raise BlockedError()
    if blocked:
        person.do_not_contact = True
    db.session.add(person)
    db.session.commit()


def _contact_changed(person):
    attrs = db.inspect(person).attrs
    return attrs.email.history.has_changes() or attrs.phone.history.has_changes()


def log_contact(person, on, channel, note, next_step, next_step_on, informed):
    """Note a contact and replace the planned next step in one go."""
    if on:
        label = f"{on.isoformat()} · {channel.value}" if channel else on.isoformat()
        entry = f"{label}: {note.strip()}" if note.strip() else label
        person.notes = f"{entry}\n{person.notes}".strip()
        person.last_contact_on = max(on, person.last_contact_on or on)
    if informed and not person.informed_on:
        person.informed_on = on or today()
    person.next_step = next_step.strip()
    person.next_step_on = next_step_on
    db.session.commit()
