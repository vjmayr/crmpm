from datetime import datetime, timedelta, timezone

from app.crm.models import Lead, Offer, OfferStatus, Person, QualificationStatus
from app.crm.services import create_proposal
from app.services.removal import contact_removal_days, removal_days


def make_lead(db, name="Ada Lovelace", age_days=1000):
    person = Person(name=name, qualification_status=QualificationStatus.QUALIFIED)
    created_at = datetime.now(timezone.utc) - timedelta(days=age_days)
    lead = Lead(person=person, created_at=created_at)
    db.session.add_all([person, lead])
    db.session.commit()
    return lead


def test_removal_pages_require_login(client, db):
    person_id = make_lead(db).person_id
    assert client.get("/crm/removal").status_code == 302
    assert client.post("/crm/removal", data={"days": "5"}).status_code == 302
    assert client.post(f"/crm/people/{person_id}/remove").status_code == 302
    assert Person.query.count() == 1


def test_review_list_shows_marked_leads_only(logged_in_client, db):
    make_lead(db)
    make_lead(db, "Grace Hopper", age_days=1)
    body = logged_in_client.get("/crm/removal").get_data(as_text=True)
    assert "Ada Lovelace" in body
    assert "Grace Hopper" not in body


def test_review_list_shows_contacts_without_a_lead(logged_in_client, db):
    created_at = datetime.now(timezone.utc) - timedelta(days=1000)
    db.session.add(Person(name="Alan Turing", created_at=created_at))
    db.session.commit()
    body = logged_in_client.get("/crm/removal").get_data(as_text=True)
    assert "Alan Turing" in body
    assert "1000 days" in body


def test_days_are_adjustable(logged_in_client, db):
    make_lead(db, age_days=10)
    response = logged_in_client.post(
        "/crm/removal", data={"days": "7", "contact_days": "9"}, follow_redirects=True
    )
    assert (removal_days(), contact_removal_days()) == (7, 9)
    assert "Ada Lovelace" in response.get_data(as_text=True)


def test_invalid_days_are_rejected(logged_in_client, db):
    before = removal_days()
    for value in ("0", "-3", "abc", "", "99999999999"):
        for data in (
            {"days": value, "contact_days": "9"},
            {"days": "7", "contact_days": value},
        ):
            response = logged_in_client.post("/crm/removal", data=data)
            assert response.status_code == 200
    assert removal_days() == contact_removal_days() == before


def test_remove_person(logged_in_client, db):
    person_id = make_lead(db).person_id
    url = f"/crm/people/{person_id}/remove"
    assert logged_in_client.get(url).status_code == 405
    response = logged_in_client.post(url, follow_redirects=True)
    assert response.status_code == 200
    assert "Ada Lovelace" not in response.get_data(as_text=True)
    assert Person.query.count() == Lead.query.count() == 0


def test_remove_from_review_list_returns_there(logged_in_client, db):
    person_id = make_lead(db).person_id
    response = logged_in_client.post(
        f"/crm/people/{person_id}/remove", data={"from_review": "1"}
    )
    assert response.location == "/crm/removal"


def test_confirmation_matches_what_will_happen(logged_in_client, db, test_user):
    lead = make_lead(db)
    url = f"/crm/people/{lead.person_id}"
    proposal = create_proposal(lead, "Website", "text", test_user)
    body = logged_in_client.get(url).get_data(as_text=True)
    assert "all their proposals and offers" in body

    db.session.add(
        Offer(
            proposal_version_id=proposal.versions[0].id, status=OfferStatus.ACCEPTED
        )
    )
    db.session.commit()
    body = logged_in_client.get(url).get_data(as_text=True)
    assert "accepted deal" in body
    response = logged_in_client.post(f"{url}/remove", follow_redirects=True)
    assert "accepted deal was kept" in response.get_data(as_text=True)
    assert Person.query.one().name == "Removed person"
