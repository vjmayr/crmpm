from datetime import datetime, time, timedelta, timezone

import pytest

from app import create_app
from app.core.clock import today
from app.core.models import User
from app.crm.models import Person, Source
from app.extensions import db as _db


@pytest.fixture()
def app(tmp_path):
    app = create_app("testing", instance_path=str(tmp_path))
    with app.app_context():
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def db(app):
    return _db


@pytest.fixture()
def client(app):
    user = User(email="me@example.com")
    user.set_password("password123")
    _db.session.add(user)
    _db.session.commit()
    client = app.test_client()
    client.post("/login", data={"email": "me@example.com", "password": "password123"})
    return client


@pytest.fixture()
def make_person(db):
    def make(name="Ada Example", days_old=0, **values):
        created = datetime.combine(today() - timedelta(days=days_old), time(12), timezone.utc)
        values = {"source": Source.REFERRAL, "obtained_on": created.date(), **values}
        person = Person(name=name, created_at=created, **values)
        db.session.add(person)
        db.session.commit()
        return person

    return make
