"""Flags, erasure and the blocklist. Nothing here ever erases without being asked.

Services change the session and commit; routes never set these fields themselves.
"""
import csv
import hashlib
import hmac
import os
import re
from datetime import timedelta

from flask import current_app

from app.core.clock import today
from app.crm.models import Channel, Permission, PermissionStatus, Person
from app.extensions import db
from app.privacy.models import (
    BlocklistEntry,
    ErasureReason,
    PrivacyRequest,
    PrivacySettings,
    RequestKind,
)


class PrivacyError(Exception):
    """The message is shown to the user."""


# --- Settings and review dates ---------------------------------------------


def settings():
    row = db.session.get(PrivacySettings, 1)
    if row is None:
        row = PrivacySettings(id=1, prospect_review_days=180)
        db.session.add(row)
        db.session.commit()
    return row


def review_on(person, review_days):
    """The day a person comes up for review if nothing else happens."""
    active_on = person.last_contact_on or person.created_at.date()
    dates = [active_on + timedelta(days=review_days), person.keep_until, person.next_step_on]
    return max(d for d in dates if d)


def flag_text(person, review_days):
    """Why the person is flagged for a decision, or None."""
    if person.flagged_on:
        return person.flag_reason
    due = review_on(person, review_days)
    if due > today():
        return None
    if person.keep_until == due:
        return f"Kept until {due:%d %b %Y}: {person.keep_reason}"
    return f"No activity since {(person.last_contact_on or person.created_at.date()):%d %b %Y}"


def flag(person, reason):
    if not reason.strip():
        raise PrivacyError("Say why this person should be reviewed.")
    person.flagged_on = today()
    person.flag_reason = reason.strip()
    db.session.commit()


def keep(person, reason, until):
    if any(r.kind is RequestKind.ERASURE and not r.closed_on for r in person.requests):
        raise PrivacyError("Answer the open erasure request first.")
    if not reason.strip():
        raise PrivacyError("Keeping someone's data needs a reason.")
    if until is None or until <= today():
        raise PrivacyError("Choose a new review date in the future.")
    person.keep_reason = reason.strip()
    person.keep_until = until
    person.flagged_on = None
    person.flag_reason = ""
    db.session.commit()


# --- Permissions and requests ----------------------------------------------


def set_permission(person, channel, status, basis, recorded_on=None):
    basis = basis.strip()
    if status is PermissionStatus.ALLOWED and not basis:
        raise PrivacyError("Note how and when permission was given. You may have to prove it.")
    entry = person.permission(channel)
    if status is PermissionStatus.UNKNOWN:
        if entry:
            person.permissions.remove(entry)
    else:
        if entry is None:
            entry = Permission(channel=channel)
            person.permissions.append(entry)
        entry.status = status
        entry.basis = basis
        entry.recorded_on = recorded_on or today()
    db.session.commit()


def open_request(person, kind, received_on):
    if received_on is None or received_on > today():
        raise PrivacyError("The request date can't be in the future.")
    if any(r.kind is kind and not r.closed_on for r in person.requests):
        raise PrivacyError("There is already an open request of this kind.")
    request = PrivacyRequest(kind=kind, received_on=received_on)
    person.requests.append(request)
    if kind is RequestKind.OBJECTION:
        person.do_not_contact = True
    if kind in (RequestKind.OBJECTION, RequestKind.ERASURE):
        person.flagged_on = today()
        person.flag_reason = kind.value
    db.session.commit()
    return request


def close_request(request, outcome):
    if request.closed_on:
        raise PrivacyError("This request is already closed.")
    if not outcome.strip():
        raise PrivacyError("Note what you did or answered.")
    request.closed_on = today()
    request.outcome = outcome.strip()
    db.session.commit()


# --- Blocklist -------------------------------------------------------------


def normalize_phone(phone):
    """Digits in international form; numbers without a prefix count as German."""
    digits = re.sub(r"[^\d+]", "", phone.replace("(0)", ""))
    if digits.startswith("+"):
        digits = digits[1:]
    elif digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = "49" + digits[1:]
    return digits.replace("+", "")


def _hash(kind, value):
    if not value:
        return None
    key = current_app.config["BLOCKLIST_KEY"].encode()
    return hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def contact_hashes(email, phone):
    return (
        _hash("email", (email or "").strip().lower()),
        _hash("phone", normalize_phone(phone or "")),
    )


def find_blocked(email, phone):
    email_hash, phone_hash = contact_hashes(email, phone)
    matches = []
    if email_hash:
        matches.append(BlocklistEntry.email_hash == email_hash)
    if phone_hash:
        matches.append(BlocklistEntry.phone_hash == phone_hash)
    return BlocklistEntry.query.filter(db.or_(*matches)).first() if matches else None


def unblock(entry):
    _write_log(entry.person_uid, "unblock", "")
    db.session.delete(entry)
    db.session.commit()


# --- Erasure ---------------------------------------------------------------


def suggest_blocklist(person):
    return (
        person.do_not_contact
        or any(p.status is PermissionStatus.OBJECTED for p in person.permissions)
        or any(r.kind is RequestKind.OBJECTION for r in person.requests)
    )


def erase(person, reason, blocklist=False, with_organization=False):
    """Remove everything held on the person. There is no undo."""
    if blocklist and not (person.email or normalize_phone(person.phone)):
        raise PrivacyError("The blocklist needs an email address or a phone number.")
    organization = person.organization
    if with_organization and (organization is None or organization.people != [person]):
        raise PrivacyError("The organization has other people, so it stays.")

    # Logged first: if the log can't be written, nothing is erased.
    _write_log(person.uid, "erase+block" if blocklist else "erase", reason.name)
    if blocklist:
        _block(person, reason)
    db.session.delete(person)
    if with_organization:
        db.session.delete(organization)
    db.session.commit()


def _block(person, reason):
    if BlocklistEntry.query.filter_by(person_uid=person.uid).first():
        return
    email_hash, phone_hash = contact_hashes(person.email, person.phone)
    db.session.add(
        BlocklistEntry(
            person_uid=person.uid, email_hash=email_hash, phone_hash=phone_hash, reason=reason
        )
    )


# The log lives outside the database, so restoring an old copy of the database
# doesn't lose it. It holds random IDs only, no names or contact data.


def _log_path():
    return os.path.join(current_app.instance_path, "erasure_log.csv")


def _write_log(uid, action, reason):
    with open(_log_path(), "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([today().isoformat(), uid, action, reason])


def _read_log():
    """{uid: (reason name, blocked?)} for every person erased so far."""
    erased = {}
    try:
        with open(_log_path(), newline="", encoding="utf-8") as f:
            for _day, uid, action, reason in csv.reader(f):
                if action == "unblock":
                    if uid in erased:
                        erased[uid] = (erased[uid][0], False)
                else:
                    erased[uid] = (reason, action == "erase+block")
    except FileNotFoundError:
        pass
    return erased


def returned_people():
    """Erased people who are back because an old database was restored."""
    uids = set(_read_log())
    if not uids:
        return []
    return [p for p in Person.query.all() if p.uid in uids]


def erase_returned():
    log = _read_log()
    people = returned_people()
    for person in people:
        reason, blocked = log[person.uid]
        if blocked:
            _block(person, ErasureReason[reason])
        db.session.delete(person)
    db.session.commit()
    return len(people)


# --- Copy of a person's data -----------------------------------------------


def data_copy(person):
    """Everything held on one person, as text they can read."""
    day = lambda d: d.strftime("%d %b %Y") if d else ""  # noqa: E731
    rows = [
        ("Name", person.name),
        ("Role", person.job_title),
        ("Organization", person.organization.name if person.organization else ""),
        ("Email", person.email),
        ("Phone", person.phone),
        ("LinkedIn", person.linkedin_url),
        ("Source of the data", f"{person.source.value} {person.source_detail}".strip()),
        ("Obtained on", day(person.obtained_on)),
        ("Informed about data use on", day(person.informed_on)),
        ("Campaign", person.campaign.name if person.campaign else ""),
        ("Do not contact", "yes" if person.do_not_contact else "no"),
        ("Last contact", day(person.last_contact_on)),
        ("Planned next step", f"{day(person.next_step_on)} {person.next_step}".strip()),
        ("Flagged for review", f"{day(person.flagged_on)} {person.flag_reason}".strip()),
        ("Kept until", f"{day(person.keep_until)} {person.keep_reason}".strip()),
        ("Record created", day(person.created_at)),
        ("Internal ID", person.uid),
    ]
    rows += [
        (
            f"Permission, {p.channel.value}",
            f"{p.status.value}, {day(p.recorded_on)} {p.basis}".strip(),
        )
        for p in sorted(person.permissions, key=lambda p: list(Channel).index(p.channel))
    ]
    rows += [
        (
            "Privacy request",
            f"{r.kind.value}, received {day(r.received_on)}"
            + (f", closed {day(r.closed_on)}: {r.outcome}" if r.closed_on else ", open"),
        )
        for r in person.requests
    ]
    lines = [f"Data held on {person.name}, as of {day(today())}", ""]
    lines += [f"{label}: {value or '-'}" for label, value in rows]
    lines += ["", "Notes:", person.notes or "-"]
    return "\n".join(lines) + "\n"
