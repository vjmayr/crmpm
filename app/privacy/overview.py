"""What needs attention, for the Today page and the person page."""
from collections import namedtuple

from sqlalchemy.orm import joinedload

from app.core.clock import today
from app.crm.models import Channel, Person
from app.privacy.models import PrivacyRequest
from app.privacy.services import flag_text, returned_people, settings

Item = namedtuple("Item", "person text due anchor")


def attention():
    """Lists of items per topic, most urgent first."""
    days = settings().prospect_review_days
    people = Person.query.options(joinedload(Person.organization)).all()
    requests = (
        PrivacyRequest.query.filter(PrivacyRequest.closed_on.is_(None))
        .options(joinedload(PrivacyRequest.person))
        .all()
    )
    by_due = lambda items: sorted(items, key=lambda i: (i.due, i.person.name))  # noqa: E731
    return {
        "returned": returned_people(),
        "requests": by_due(Item(r.person, r.kind.value, r.due_on, "requests") for r in requests),
        "inform": by_due(
            Item(p, "Tell them how you use their data", p.inform_by, "contact")
            for p in people
            if p.inform_by
        ),
        "steps": by_due(
            Item(p, p.next_step, p.next_step_on, "contact")
            for p in people
            if p.next_step_on and p.next_step_on <= today() and not p.do_not_contact
        ),
        "flags": by_due(
            Item(p, text, p.flagged_on or today(), "review")
            for p in people
            if (text := flag_text(p, days))
        ),
        "no_step": sorted(
            (p for p in people if not p.next_step_on and not p.do_not_contact),
            key=lambda p: p.name,
        ),
    }


def guidance(person):
    """The next things to do for one person: (urgent?, text, anchor)."""
    steps = []
    for request in person.requests:
        if not request.closed_on:
            steps.append(
                (True, f"{request.kind.value}: answer by {request.due_on:%d %b %Y}", "requests")
            )
    text = flag_text(person, settings().prospect_review_days)
    if text:
        steps.append((True, f"Decide whether to keep or erase. {text}", "review"))
    if person.inform_by:
        steps.append(
            (
                person.inform_by <= today(),
                f"Tell them how you use their data by {person.inform_by:%d %b %Y}",
                "contact",
            )
        )
    if person.do_not_contact:
        return steps
    if not any(person.may_contact(c)[0] for c in Channel if c is not Channel.POST):
        steps.append((False, "Record a permission before you advertise to them", "permissions"))
    if not person.next_step_on:
        steps.append((False, "Plan a next step", "contact"))
    elif person.next_step_on <= today():
        steps.append((True, f"Due: {person.next_step}", "contact"))
    return steps
