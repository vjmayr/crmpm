"""Removal of people, and the schedule that marks stale leads for review.

Lives in app/services/ because "business relationship" is a projects-domain
fact (Customer) about a CRM record (CLAUDE.md rule #4).

Marking is computed on read: nothing is stored on the lead, no job has to run,
and nothing is ever deleted automatically. remove_person() is only called from
an explicit user action.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from app.crm.models import (
    Estimation,
    Lead,
    Offer,
    OfferStatus,
    Person,
    Proposal,
    ProposalVersion,
    RemovalSchedule,
)
from app.extensions import db
from app.projects.models import Customer

DEFAULT_REMOVAL_DAYS = 180
REMOVED_NAME = "Removed person"
_SCHEDULE_ID = 1


def removal_days():
    schedule = db.session.get(RemovalSchedule, _SCHEDULE_ID)
    return schedule.days if schedule else DEFAULT_REMOVAL_DAYS


def contact_removal_days():
    schedule = db.session.get(RemovalSchedule, _SCHEDULE_ID)
    return schedule.contact_days if schedule else DEFAULT_REMOVAL_DAYS


def set_removal_schedule(days, contact_days):
    """days applies to Leads, contact_days to People who never became one."""
    if days < 1 or contact_days < 1:
        raise ValueError("days must be at least 1")
    schedule = db.session.get(RemovalSchedule, _SCHEDULE_ID)
    if schedule is None:
        schedule = RemovalSchedule(id=_SCHEDULE_ID)
        db.session.add(schedule)
    schedule.days = days
    schedule.contact_days = contact_days
    db.session.commit()


def _cutoff(days, now):
    return (now or datetime.now(timezone.utc)) - timedelta(days=days)


def leads_marked_for_removal(now=None):
    """Leads past the schedule with no history and no business relationship.

    History: a proposal, or any recorded discovery field. `source` does not
    count, since it only says where the contact came from.
    Business relationship: the person's organization is a Customer.
    """
    return (
        Lead.query.join(Person, Lead.person_id == Person.id)
        .outerjoin(Customer, Customer.organization_id == Person.organization_id)
        .options(joinedload(Lead.person).joinedload(Person.organization))
        .filter(
            Lead.created_at <= _cutoff(removal_days(), now),
            Lead.pain_points.is_(None),
            Lead.timeline.is_(None),
            Lead.budget_range.is_(None),
            Lead.discovery_notes.is_(None),
            ~Lead.proposals.any(),
            Customer.id.is_(None),
        )
        .order_by(Lead.created_at)
        .all()
    )


def contacts_marked_for_removal(now=None):
    """People past their own schedule who never became a Lead and have no
    business relationship. The data model records no history for them."""
    return (
        Person.query.outerjoin(Lead, Lead.person_id == Person.id)
        .outerjoin(Customer, Customer.organization_id == Person.organization_id)
        .options(joinedload(Person.organization))
        .filter(
            Person.created_at <= _cutoff(contact_removal_days(), now),
            Lead.id.is_(None),
            Customer.id.is_(None),
        )
        .order_by(Person.created_at)
        .all()
    )


def has_accepted_offer(person):
    return (
        Offer.query.join(ProposalVersion, Offer.proposal_version_id == ProposalVersion.id)
        .join(Proposal, ProposalVersion.proposal_id == Proposal.id)
        .join(Lead, Proposal.lead_id == Lead.id)
        .filter(Lead.person_id == person.id, Offer.status == OfferStatus.ACCEPTED)
        .first()
        is not None
    )


def remove_person(person):
    """Permanently remove a person, atomically. The Organization always stays.

    Without an accepted offer, the person, lead, proposals, versions,
    estimations and offers are deleted (returns True). With one, only the
    personal fields are blanked and the deal stays (returns False).
    """
    try:
        erase = not has_accepted_offer(person)
        if erase:
            _delete_person_tree(person.id)
        else:
            _blank_personal_fields(person)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return erase


def _blank_personal_fields(person):
    person.name = REMOVED_NAME
    person.email = None
    person.phone = None
    person.permission_to_contact = False
    lead = person.lead
    lead.source = None
    lead.pain_points = None
    lead.timeline = None
    lead.budget_range = None
    lead.discovery_notes = None


def _delete_person_tree(person_id):
    """The one sanctioned deletion of ProposalVersion rows (invariant #3).

    Bulk deletes skip the ORM listener that rejects every other version
    delete, so that guard stays in force for the rest of the app.
    """
    leads = select(Lead.id).where(Lead.person_id == person_id)
    proposals = select(Proposal.id).where(Proposal.lead_id.in_(leads))
    versions = select(ProposalVersion.id).where(
        ProposalVersion.proposal_id.in_(proposals)
    )
    # Children first, so foreign keys hold at every step.
    for statement in (
        delete(Offer).where(Offer.proposal_version_id.in_(versions)),
        delete(Estimation).where(Estimation.proposal_version_id.in_(versions)),
        delete(ProposalVersion).where(ProposalVersion.proposal_id.in_(proposals)),
        delete(Proposal).where(Proposal.lead_id.in_(leads)),
        delete(Lead).where(Lead.person_id == person_id),
        delete(Person).where(Person.id == person_id),
    ):
        db.session.execute(statement, execution_options={"synchronize_session": False})
    db.session.expire_all()
