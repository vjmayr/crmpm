import io
from datetime import timedelta

import pytest

from app.core.clock import today
from app.crm.models import Campaign, Organization, Person
from app.privacy.models import BlocklistEntry

PERSON = {"name": "Ada", "source": "REFERRAL", "obtained_on": str(today()),
          "organization_id": 0, "campaign_id": 0}  # fmt: skip


def test_everything_needs_a_login(app):
    client = app.test_client()
    for rule in app.url_map.iter_rules():
        if rule.endpoint in ("static", "core.login"):
            continue
        method = "GET" if "GET" in rule.methods else "POST"
        path = rule.build({a: "people" if a == "kind" else 1 for a in rule.arguments})[1]
        response = client.open(path, method=method)
        assert response.status_code == 302 and "/login" in response.location, path


@pytest.mark.parametrize("target", ["https://evil.example", "//evil.example", "/\\evil.example"])
def test_login_never_leaves_the_app(app, client, target):
    client.post("/logout")
    response = client.post(
        f"/login?next={target}", data={"email": "me@example.com", "password": "password123"}
    )
    assert response.location == "/"


def test_pages_render_empty_and_filled(client, db, make_person):
    pages = ["/", "/people", "/organizations", "/campaigns", "/files", "/privacy/",
             "/people/new", "/organizations/new", "/campaigns/new",
             "/files/import/people", "/files/import/organizations"]  # fmt: skip
    for page in pages:
        assert client.get(page).status_code == 200, page
    org, campaign = Organization(name="Org", code="ORG"), Campaign(name="Spring")
    person = make_person(days_old=400, organization=org, campaign=campaign, email="a@b.de")
    detail = f"/people/{person.id}"
    pages += [detail, f"{detail}/edit", f"/privacy{detail}/erase", f"/privacy{detail}/copy.txt",
              f"/organizations/{org.id}", f"/campaigns/{campaign.id}/edit",
              "/files/people.csv", "/files/organizations.csv"]  # fmt: skip
    for page in pages:
        assert client.get(page).status_code == 200, page


def test_add_person_with_new_organization(client):
    client.post("/people/new", data={**PERSON, "new_organization": "Neu GmbH"})
    assert Person.query.one().organization.code == "NEU"


def test_source_is_required_and_duplicates_are_refused(client, make_person):
    assert b"Not a valid choice" in client.post("/people/new", data={**PERSON, "source": "x"}).data
    make_person("Bo", email="bo@x.de")
    page = client.post("/people/new", data={**PERSON, "email": "BO@x.de"})
    assert b"Bo already has this" in page.data
    assert Person.query.count() == 1


def test_erase_and_blocklist_from_the_browser(client, make_person):
    person = make_person(email="ada@x.de")
    url = f"/privacy/people/{person.id}/erase"
    client.post(url, data={"blocklist": "y"})
    assert Person.query.count() == 1  # a reason is required
    client.post(url, data={"reason": "OBJECTED", "blocklist": "y"})
    assert Person.query.count() == 0 and BlocklistEntry.query.count() == 1
    page = client.post("/people/new", data={**PERSON, "email": "ada@x.de"})
    assert b"on your blocklist" in page.data and Person.query.count() == 0
    client.post("/people/new", data={**PERSON, "email": "ada@x.de", "contacted_me": "y"})
    assert Person.query.one().do_not_contact


def test_log_contact_updates_everything_at_once(client, make_person):
    person = make_person(notes="Older")
    soon = today() + timedelta(days=3)
    client.post(
        f"/people/{person.id}/contact",
        data={"on": str(today()), "channel": "PHONE", "note": "Good talk", "informed": "y",
              "next_step": "Send idea", "next_step_on": str(soon)},
    )  # fmt: skip
    assert person.notes == f"{today()} · Phone: Good talk\nOlder"
    assert (person.last_contact_on, person.informed_on) == (today(), today())
    assert (person.next_step, person.next_step_on) == ("Send idea", soon)


def test_next_step_needs_a_date(client, make_person):
    person = make_person()
    page = client.post(f"/people/{person.id}/contact", data={"next_step": "Call"})
    assert b"Choose a date" in page.data and not person.next_step


def test_filters(client, make_person):
    make_person("Özlem Quiet", days_old=400)
    make_person("Busy", next_step="Call", next_step_on=today())
    for query, expected in {
        "view=flagged": ["Quiet"], "view=no_step": ["Quiet"], "q=özlem": ["Quiet"],
        "view=may_POST": ["Quiet", "Busy"], "view=may_EMAIL": [], "view=may_nonsense": ["Busy"],
    }.items():  # fmt: skip
        page = client.get(f"/people?{query}", headers={"HX-Request": "true"}).text
        assert "<html" not in page
        for name in ("Quiet", "Busy"):
            if name in expected:
                assert name in page, query
            elif query != "view=may_nonsense":
                assert name not in page, query


def test_deleting_a_campaign_keeps_its_people(client, make_person):
    person = make_person(campaign=Campaign(name="Spring"))
    client.post(f"/campaigns/{person.campaign_id}/delete")
    assert Campaign.query.count() == 0 and person.campaign is None


def test_import_previews_before_it_adds(client):
    data = {"source": "EVENT", "obtained_on": str(today()), "campaign_id": 0}
    file = (io.BytesIO(b"name;notes\nAda;<b>hi</b>\n"), "a.csv")
    page = client.post("/files/import/people", data={**data, "file": file}).text
    assert "1 will be added" in page and Person.query.count() == 0
    client.post(
        "/files/import/people",
        data={**data, "content": "name;notes\nAda;<b>hi</b>\n", "confirm": "1"},
    )
    assert Person.query.one().notes == "<b>hi</b>"


def test_no_sales_steps_for_people_who_must_not_be_contacted(client, make_person):
    make_person(next_step="Send pitch", next_step_on=today(), do_not_contact=True)
    assert "Send pitch" not in client.get("/").text


def test_back_button_gets_the_whole_page(client):
    headers = {"HX-Request": "true", "HX-History-Restore-Request": "true"}
    assert "<html" in client.get("/people?q=a", headers=headers).text
