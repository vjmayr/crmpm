from datetime import date, timedelta

import pytest

from app.core.clock import add_month, today
from app.crm.models import Channel, Organization, Permission, PermissionStatus, Person, Source
from app.crm.services import BlockedError, save_person
from app.privacy import services
from app.privacy.models import BlocklistEntry, ErasureReason, PrivacyRequest, RequestKind
from app.privacy.overview import attention
from app.privacy.services import PrivacyError

LATER = timedelta(days=30)


def flagged(person):
    return services.flag_text(person, 180) is not None


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2027, 1, 31), date(2027, 2, 28)),
        (date(2026, 12, 31), date(2027, 1, 31)),
        (date(2027, 3, 5), date(2027, 4, 5)),
    ],
)
def test_one_month_deadline(day, expected):
    assert add_month(day) == expected


# --- Flags never erase ------------------------------------------------------


def test_inactive_people_are_flagged_but_stay(make_person):
    old, new = make_person(days_old=180), make_person("New", days_old=179)
    assert flagged(old) and not flagged(new)
    attention()
    assert Person.query.count() == 2


def test_contact_or_planned_step_postpones_the_flag(make_person):
    assert not flagged(make_person(days_old=400, last_contact_on=today()))
    assert not flagged(make_person(days_old=400, next_step_on=today() + LATER))


def test_keep_needs_reason_and_future_date(make_person):
    person = make_person(days_old=400)
    with pytest.raises(PrivacyError):
        services.keep(person, " ", today() + LATER)
    with pytest.raises(PrivacyError):
        services.keep(person, "Talks resume in spring", today())
    services.keep(person, "Talks resume in spring", today() + LATER)
    assert not flagged(person)


def test_flag_returns_when_the_keep_date_arrives(make_person):
    person = make_person(days_old=400, keep_reason="Spring", keep_until=today())
    assert "Spring" in services.flag_text(person, 180)


def test_keep_clears_a_manual_flag(make_person):
    person = make_person()
    services.flag(person, "Left the company")
    assert flagged(person)
    services.keep(person, "Still a referrer", today() + LATER)
    assert not flagged(person)


# --- Requests ---------------------------------------------------------------


def test_open_erasure_request_blocks_keeping(make_person):
    person = make_person()
    request = services.open_request(person, RequestKind.ERASURE, today())
    assert flagged(person) and request.due_on == add_month(today())
    with pytest.raises(PrivacyError):
        services.keep(person, "I'd like to", today() + LATER)
    services.close_request(request, "Must keep the contract")
    services.keep(person, "Contract retention", today() + LATER)


def test_objection_stops_contact_on_every_channel(make_person):
    person = make_person()
    services.set_permission(person, Channel.EMAIL, PermissionStatus.ALLOWED, "Form, 1 May")
    services.open_request(person, RequestKind.OBJECTION, today())
    assert not any(person.may_contact(c)[0] for c in Channel)


# --- Permissions ------------------------------------------------------------


def test_default_permissions(make_person):
    person = make_person()
    assert [c for c in Channel if person.may_contact(c)[0]] == [Channel.POST]


def test_allowing_needs_evidence(make_person):
    with pytest.raises(PrivacyError):
        services.set_permission(make_person(), Channel.EMAIL, PermissionStatus.ALLOWED, "")


def test_contactable_agrees_with_may_contact(make_person):
    people = [make_person("None recorded"), make_person("Blocked", do_not_contact=True)]
    for status in (PermissionStatus.ALLOWED, PermissionStatus.OBJECTED):
        for dnc in (False, True):
            person = make_person(f"{status.name} {dnc}", do_not_contact=dnc)
            for channel in Channel:
                services.set_permission(person, channel, status, "note")
            people.append(person)
    for channel in Channel:
        expected = {p.name for p in people if p.may_contact(channel)[0]}
        assert {p.name for p in Person.contactable(channel)} == expected


# --- Informing people --------------------------------------------------------


def test_inform_deadline(make_person):
    assert make_person().inform_by == add_month(today())
    assert make_person(source=Source.DIRECT).inform_by == today()
    assert make_person(last_contact_on=today()).inform_by == today()
    assert make_person(informed_on=today()).inform_by is None


# --- Erasure and blocklist --------------------------------------------------


def test_erase_leaves_nothing_behind(db, make_person):
    person = make_person(email="ada@example.com")
    services.set_permission(person, Channel.EMAIL, PermissionStatus.ALLOWED, "Form")
    services.open_request(person, RequestKind.ERASURE, today())
    services.erase(person, ErasureReason.REQUESTED)
    for model in (Person, Permission, PrivacyRequest, BlocklistEntry):
        assert model.query.count() == 0


def test_blocklist_holds_no_readable_data(app, make_person):
    person = make_person(email="Ada@Example.com", phone="0170 1234567")
    services.erase(person, ErasureReason.OBJECTED, blocklist=True)
    entry = BlocklistEntry.query.one()
    log = (open(services._log_path(), encoding="utf-8")).read()
    stored = " ".join(str(getattr(entry, c.name)) for c in entry.__table__.columns) + log
    for secret in ("ada", "example", "1701234567"):
        assert secret not in stored.lower()


@pytest.mark.parametrize(
    "email, phone",
    [("ADA@example.com ", ""), ("", "+49 170 1234567"), ("", "0049 (0)170-1234567")],
)
def test_blocked_person_is_recognized_again(make_person, email, phone):
    person = make_person(email="ada@example.com", phone="0170 1234567")
    services.erase(person, ErasureReason.OBJECTED, blocklist=True)
    again = Person(name="A. E.", email=email, phone=phone, source=Source.OTHER)
    with pytest.raises(BlockedError):
        save_person(again)
    save_person(again, contacted_me=True)
    assert again.do_not_contact


def test_editing_can_not_sneak_in_a_blocked_address(db, make_person):
    services.erase(make_person(email="ada@example.com"), ErasureReason.OBJECTED, blocklist=True)
    other = make_person("Other")
    other.email = "ada@example.com"
    with pytest.raises(BlockedError):
        save_person(other)


def test_blocklist_needs_an_address(make_person):
    with pytest.raises(PrivacyError):
        services.erase(make_person(), ErasureReason.OBJECTED, blocklist=True)
    assert Person.query.count() == 1


def test_organization_goes_only_with_its_last_person(db, make_person):
    org = Organization(name="Ada Example", code="ADA")
    first, second = make_person(organization=org), make_person("Bo", organization=org)
    with pytest.raises(PrivacyError):
        services.erase(first, ErasureReason.NOT_NEEDED, with_organization=True)
    services.erase(first, ErasureReason.NOT_NEEDED)
    assert Organization.query.count() == 1
    services.erase(second, ErasureReason.NOT_NEEDED, with_organization=True)
    assert Organization.query.count() == 0


def test_restored_backup_is_noticed_and_cleaned(db, make_person):
    person = make_person(email="ada@example.com")
    uid = person.uid
    services.erase(person, ErasureReason.OBJECTED, blocklist=True)
    # A restored backup has the person again, but not the blocklist entry.
    BlocklistEntry.query.delete()
    make_person(email="ada@example.com", uid=uid)
    make_person("Someone else")
    assert [p.uid for p in attention()["returned"]] == [uid]
    assert services.erase_returned() == 1
    assert [p.name for p in Person.query] == ["Someone else"]
    assert services.find_blocked("ada@example.com", "")


def test_unblocked_person_is_not_blocked_again_after_a_restore(make_person):
    person = make_person(email="ada@example.com")
    uid = person.uid
    services.erase(person, ErasureReason.OBJECTED, blocklist=True)
    services.unblock(BlocklistEntry.query.one())
    make_person(email="ada@example.com", uid=uid)
    services.erase_returned()
    assert BlocklistEntry.query.count() == 0


def test_data_copy_has_every_field_with_content(db, make_person):
    org = Organization(name="Org Ltd", code="ORG")
    values = {
        "job_title": "Head", "email": "a@b.de", "phone": "123", "linkedin_url": "https://l.de/a",
        "notes": "A note", "source_detail": "By Bo", "next_step": "Call", "flag_reason": "Moved",
        "keep_reason": "Spring",
    }  # fmt: skip
    person = make_person(organization=org, **values)
    text = services.data_copy(person)
    for value in ("Ada Example", "Org Ltd", *values.values()):
        assert value in text
