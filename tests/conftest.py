import os
import sys
from datetime import date

import bcrypt
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import seed
import server
from model import Barncrew, connect_to_db, db
from server import app


@pytest.fixture(scope="session", autouse=True)
def database(tmp_path_factory):
    """Uses a throwaway SQLite file. TEST_DATABASE_URL picks another database, and WIPES it."""

    path = tmp_path_factory.mktemp("db") / "test.db"
    connect_to_db(app, os.environ.get("TEST_DATABASE_URL", "sqlite:///%s" % path))
    app.config["TESTING"] = True


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """Makes it 2028 in every test, so dates after the starting data aren't in the future"""

    class Today(date):
        @classmethod
        def today(cls):
            return date(2028, 1, 1)

    monkeypatch.setattr(server, "date", Today)
    monkeypatch.setattr(seed, "yesterday", lambda: seed.LAST_DAY)


@pytest.fixture
def barn(monkeypatch, tmp_path):
    """The app, with the seeded dogs in a fresh database"""

    monkeypatch.chdir(ROOT)

    # real hashes, but the cheapest kind: seeding hashes 18 passwords for every test
    gensalt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: gensalt(rounds=4))

    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", str(tmp_path))

    with app.app_context():
        db.drop_all()
        db.create_all()
        assert seed.seed()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(barn):
    return barn.test_client()


@pytest.fixture
def crew(client):
    """A client signed in as a newly registered crew member"""

    details = {"email": "demo@example.com", "password": "test-pass", "fname": "Demo", "lname": "Crew"}
    client.post("/register", data=details)
    assert client.post("/sign_in", data=details).location == "/thebarn"
    return client


@pytest.fixture
def shift_id(crew):
    answer = crew.post("/addnotes", data={"date": "2027-12-20", "time": "09:00"})
    return int(answer.location.rsplit("/", 1)[1])


@pytest.fixture
def no_tables(monkeypatch):
    """The database with nothing in it, not even tables"""

    monkeypatch.chdir(ROOT)

    def clear():
        db.session.remove()
        everything = db.MetaData()
        everything.reflect(db.engine)
        everything.drop_all(db.engine)

    with app.app_context():
        clear()
        yield db.engine
        clear()
