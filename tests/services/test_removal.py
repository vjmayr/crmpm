from datetime import datetime, timedelta, timezone

import pytest

from app.crm.models import (
    Estimation,
    Lead,
    LeadStatus,
    Offer,
    OfferStatus,
    Organization,
    Person,
    PricingModel,
    Proposal,
    ProposalVersion,
    QualificationStatus,
)
from app.crm.services import (
    add_version,
    close_lead,
    create_offer,
    create_proposal,
    deny_offer,
    send_offer,
    set_estimation,
)
from app.projects.models import Customer, CustomerType, Project
from app.services.offer_acceptance import accept_offer
from app.services.removal import (
    DEFAULT_REMOVAL_DAYS,
    REMOVED_NAME,
    contact_removal_days,
    contacts_marked_for_removal,
    leads_marked_for_removal,
    remove_person,
    removal_days,
    set_removal_schedule,
)

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def make_lead(db, name="Ada", age_days=400, organization=None, **fields):
    person = Person(
        name=name,
        email=f"{name.lower()}@example.com",
        qualification_status=QualificationStatus.QUALIFIED,
        organization=organization,
    )
    lead = Lead(person=person, created_at=NOW - timedelta(days=age_days), **fields)
    db.session.add_all([person, lead])
    db.session.commit()
    return lead


# --- Schedule ---------------------------------------------------------------


def test_days_default_and_can_be_adjusted(db):
    assert removal_days() == DEFAULT_REMOVAL_DAYS
    assert contact_removal_days() == DEFAULT_REMOVAL_DAYS
    set_removal_schedule(30, 60)
    set_removal_schedule(45, 90)
    assert removal_days() == 45
    assert contact_removal_days() == 90


@pytest.mark.parametrize("days, contact_days", [(0, 5), (-1, 5), (5, 0), (5, -1)])
def test_days_must_be_positive(db, days, contact_days):
    with pytest.raises(ValueError):
        set_removal_schedule(days, contact_days)
    assert removal_days() == contact_removal_days() == DEFAULT_REMOVAL_DAYS


# --- Marking ----------------------------------------------------------------


def test_marks_only_leads_that_reached_the_age(db):
    set_removal_schedule(30, 1)
    make_lead(db, "Young", age_days=29)
    exact = make_lead(db, "Exact", age_days=30)
    old = make_lead(db, "Old", age_days=31)
    assert leads_marked_for_removal(now=NOW) == [old, exact]


@pytest.mark.parametrize(
    "field", ["pain_points", "timeline", "budget_range", "discovery_notes"]
)
def test_recorded_discovery_is_history(db, field):
    make_lead(db, **{field: "something"})
    assert leads_marked_for_removal(now=NOW) == []


def test_source_alone_is_not_history(db):
    lead = make_lead(db, source="Trade fair")
    assert leads_marked_for_removal(now=NOW) == [lead]


def test_proposal_is_history(db, test_user):
    lead = make_lead(db)
    create_proposal(lead, "Website", "text", test_user)
    assert leads_marked_for_removal(now=NOW) == []


def test_customer_organization_is_a_business_relationship(db):
    customer_org = Organization(name="Customer Ltd")
    other_org = Organization(name="Stranger Ltd")
    db.session.add_all([customer_org, other_org])
    db.session.flush()
    db.session.add(
        Customer(organization_id=customer_org.id, type=CustomerType.EXTERNAL)
    )
    make_lead(db, "Known", organization=customer_org)
    stranger = make_lead(db, "Stranger", organization=other_org)
    assert leads_marked_for_removal(now=NOW) == [stranger]


def test_closed_lead_without_history_is_marked(db):
    lead = make_lead(db)
    close_lead(lead)
    assert leads_marked_for_removal(now=NOW) == [lead]


def test_marking_never_deletes_or_changes_status(db):
    make_lead(db)
    leads_marked_for_removal(now=NOW)
    assert Lead.query.one().status == LeadStatus.OPEN
    assert Person.query.count() == 1


def make_contact(db, name, age_days, **fields):
    person = Person(name=name, created_at=NOW - timedelta(days=age_days), **fields)
    db.session.add(person)
    db.session.commit()
    return person


def test_marks_contacts_by_their_own_age_setting(db):
    set_removal_schedule(1, 30)
    make_contact(db, "Young", 29)
    exact = make_contact(db, "Exact", 30)
    old = make_contact(db, "Old", 31)
    assert contacts_marked_for_removal(now=NOW) == [old, exact]
    assert leads_marked_for_removal(now=NOW) == []


def test_people_with_a_lead_are_never_marked_as_contacts(db):
    lead = make_lead(db, discovery_notes="history")
    lead.person.created_at = NOW - timedelta(days=1000)
    db.session.commit()
    assert contacts_marked_for_removal(now=NOW) == []


@pytest.mark.parametrize("status", list(QualificationStatus))
def test_contacts_are_marked_whatever_their_qualification(db, status):
    person = make_contact(db, "Any", 400, qualification_status=status)
    assert contacts_marked_for_removal(now=NOW) == [person]


def test_contact_at_a_customer_organization_is_not_marked(db):
    organization = Organization(name="Customer Ltd")
    db.session.add(organization)
    db.session.flush()
    db.session.add(
        Customer(organization_id=organization.id, type=CustomerType.EXTERNAL)
    )
    make_contact(db, "Known", 400, organization=organization)
    assert contacts_marked_for_removal(now=NOW) == []


# --- Removal ----------------------------------------------------------------


def test_remove_person_deletes_person_and_lead_but_not_organization(db):
    organization = Organization(name="Acme")
    lead = make_lead(db, organization=organization, discovery_notes="private")
    bystander = make_lead(db, "Grace", organization=organization)
    remove_person(lead.person)
    assert Person.query.all() == [bystander.person]
    assert Lead.query.all() == [bystander]
    assert Organization.query.count() == 1


def test_remove_person_without_lead(db):
    person = Person(name="Unpromoted")
    db.session.add(person)
    db.session.commit()
    remove_person(person)
    assert Person.query.count() == 0


def make_sent_offer(lead, user):
    proposal = create_proposal(lead, "Website", "text", user)
    set_estimation(
        proposal.versions[0], pricing_model=PricingModel.FIXED, fixed_price=1000
    )
    return send_offer(create_offer(proposal.versions[0]))


def test_remove_person_erases_proposals_and_offers(db, test_user):
    lead = make_lead(db)
    offer = make_sent_offer(lead, test_user)
    deny_offer(offer)
    add_version(offer.version.proposal, "v2", test_user)
    create_offer(lead.proposals[0].versions[1])
    other = make_lead(db, "Grace")
    make_sent_offer(other, test_user)

    assert remove_person(lead.person) is True

    assert Person.query.all() == [other.person]
    assert Lead.query.all() == [other]
    for model in (Proposal, ProposalVersion, Estimation, Offer):
        assert model.query.count() == 1, model
    assert other.proposals[0].versions[0].estimation is not None


def test_accepted_deal_survives_with_personal_fields_blanked(db, test_user):
    organization = Organization(name="Acme")
    lead = make_lead(
        db,
        organization=organization,
        source="a",
        pain_points="b",
        timeline="c",
        budget_range="d",
        discovery_notes="e",
    )
    person = lead.person
    person.phone = "123"
    person.permission_to_contact = True
    offer = make_sent_offer(lead, test_user)
    project = accept_offer(offer, test_user)

    assert remove_person(person) is False

    db.session.expire_all()
    assert person.name == REMOVED_NAME
    assert person.email is None and person.phone is None
    assert person.permission_to_contact is False
    assert person.organization == organization
    for field in (
        "source",
        "pain_points",
        "timeline",
        "budget_range",
        "discovery_notes",
    ):
        assert getattr(lead, field) is None
    assert lead.status == LeadStatus.WON
    assert offer.status == OfferStatus.ACCEPTED
    assert offer.version.content == "text"
    assert Project.query.one() == project


def test_failed_removal_changes_nothing(db, test_user, monkeypatch):
    lead = make_lead(db)
    make_sent_offer(lead, test_user)

    def fail():
        raise RuntimeError("boom")

    monkeypatch.setattr(db.session, "commit", fail)
    with pytest.raises(RuntimeError):
        remove_person(lead.person)
    for model in (Person, Lead, Proposal, ProposalVersion, Estimation, Offer):
        assert model.query.count() == 1, model
