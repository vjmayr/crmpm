from app.core.clock import today
from app.crm import csv_io
from app.crm.models import Campaign, Organization, Person, Source
from app.privacy.models import ErasureReason
from app.privacy.services import erase


def load(text):
    return csv_io.import_people(text, Source.EVENT, "Fair", today(), None)


def test_german_headers_and_semicolons(db):
    text = csv_io.decode(
        "Vorname;Nachname;E-Mail;Firma;Schuhgröße\nJörg;Groß;j@g.de;Groß GmbH;44\n".encode("cp1252")
    )
    assert csv_io.preview_people(text).ignored_columns == ["Schuhgröße"]
    assert load(text) == 1
    person = Person.query.one()
    assert (person.name, person.organization.name) == ("Jörg Groß", "Groß GmbH")
    assert person.inform_by  # an import starts the clock for informing people


def test_linkedin_export_with_notes_above_the_header(db):
    text = (
        'Notes:\n"When exporting, some emails are missing"\n\n'
        "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
        "Ada,Example,https://linkedin.com/in/ada,,Org,CTO,01 May 2026\n"
    )
    assert load(text) == 1
    assert Person.query.one().job_title == "CTO"


def test_skips_duplicates_blocked_and_broken_rows(db, make_person):
    make_person(email="here@x.de")
    erase(make_person(email="gone@x.de"), ErasureReason.OBJECTED, blocklist=True)
    text = "name,email\nA,HERE@x.de\nB,gone@x.de\nC,nope\n,d@x.de\nE,e@x.de\nE2,e@x.de\n"
    rows = csv_io.preview_people(text).rows
    assert [r.status for r in rows] == ["skip"] * 4 + ["new", "skip"]
    assert "blocklist" in rows[1].note
    assert [r.line for r in rows] == [2, 3, 4, 5, 6, 7]
    assert load(text) == 1


def test_export_can_be_imported_again_and_runs_no_formulas(db, make_person):
    org = Organization(name="Org", code="ORG")
    make_person("=1+1", phone="+49 170 1", notes="Line 1\nLine 2; more", organization=org)
    text = csv_io.decode(csv_io.export_people())
    assert "'=1+1" in text and "'+49" not in text
    db.session.delete(Person.query.one())
    db.session.commit()
    load(text)
    person = Person.query.one()
    assert (person.name, person.notes) == ("=1+1", "Line 1\nLine 2; more")
    assert Organization.query.count() == 1


def test_organization_codes_are_unique(db):
    text = "name;code\nBeispiel AG;\nBeispiel GmbH;\nThird;beispiel\nÖko eG;\n"
    assert csv_io.import_organizations(text) == 4
    codes = {o.name: o.code for o in Organization.query}
    assert codes["Third"] == "BEISPIEL" and codes["Öko eG"] == "OEKO"
    assert len(set(codes.values())) == 4


def test_campaign_in_the_file_wins_over_the_chosen_one(db):
    chosen = Campaign(name="Chosen")
    db.session.add_all([chosen, Campaign(name="Spring")])
    text = "name;Kampagne\nA;SPRING\nB;Autumn\nC;autumn\nD;\n"
    csv_io.import_people(text, Source.EVENT, "", today(), chosen)
    assert [p.campaign.name for p in Person.query.order_by(Person.name)] == [
        "Spring", "Autumn", "Autumn", "Chosen",
    ]  # fmt: skip
    assert Campaign.query.count() == 3


def test_existing_names_with_umlauts_are_recognized(db):
    db.session.add_all([Organization(name="Öko eG", code="X"), Campaign(name="Übersicht")])
    load("name;organization;campaign\nA;Öko eG;Übersicht\nB;öko eg;übersicht\n")
    assert Organization.query.count() == Campaign.query.count() == 1
