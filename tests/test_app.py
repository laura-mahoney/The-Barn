import io
import os

import pytest

import seed
import server
from model import (COMMANDS, Activities, Barncrew, Barncrewshift, Commands, Dog, Dogplaymates, Dogshift,
                   Dogshiftactivities, Dogshiftcommands, Kennel, Shift, db)

JPG = b"\xff\xd8\xff\xe0 a photo"


def pupdate(client, shift_id, dog_id=1, **fields):
    return client.post("/dog/notes.json", data={"shift-id": shift_id, "dog-id": dog_id, **fields})


@pytest.fixture
def no_history(barn):
    """Clears the seeded shifts, for tests that count things"""

    for table in (Dogshiftactivities, Dogshiftcommands, Activities, Commands, Dogplaymates, Dogshift,
                  Barncrewshift, Shift):
        table.query.delete()
    db.session.commit()


def new_dog(**changes):
    photo = changes.pop("photo", JPG)
    return {"dog_name": "Rex", "breed": "Mutt", "age": "3", "gender": "Male", "altered": "true",
            "intake_date": "2026-01-01", "new_dog_pic": (io.BytesIO(photo), "photo.jpg"), **changes}


# setup

def test_seed_loads_everything_once(barn):
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert Shift.query.count() == 9
    assert Dogshift.query.count() == 78
    assert all(member.password.startswith("$2") for member in Barncrew.query)
    assert seed.seed() is False
    assert Dog.query.count() == 15


# signing in

def test_seeded_crew_can_sign_in(client):
    member = Barncrew.query.first()
    answer = client.post("/sign_in", data={"email": member.email, "password": "password"})
    assert answer.location == "/thebarn"


def test_wrong_password_and_unreadable_password(client):
    member = Barncrew.query.first()
    assert client.post("/sign_in", data={"email": member.email, "password": "nope"}).location == "/sign_in"

    member.password = "not a hash"
    db.session.commit()
    assert client.post("/sign_in", data={"email": member.email, "password": "not a hash"}).location == "/sign_in"


def test_register_rejects_blanks_and_accepts_long_emails(client):
    before = Barncrew.query.count()
    client.post("/register", data={"email": "", "password": "", "fname": "", "lname": ""})
    assert Barncrew.query.count() == before

    client.post("/register", data={"email": "a.very.long.address.here@example.com", "password": "x",
                                   "fname": "Long", "lname": "Mail"})
    assert Barncrew.query.count() == before + 1


def test_register_rejects_passwords_bcrypt_cannot_hash(client):
    before = Barncrew.query.count()
    answer = client.post("/register", data={"email": "new@example.com", "password": "x" * 73,
                                            "fname": "New", "lname": "Crew"})
    assert answer.location == "/register"
    assert Barncrew.query.count() == before


@pytest.mark.parametrize("method, path, status", [
    ("get", "/thebarn", 302), ("post", "/addnotes", 302), ("get", "/addnotes/1", 302),
    ("post", "/submitnotes", 302), ("post", "/adddog", 302), ("post", "/dog/notes.json", 401),
    ("get", "/friends.json", 401), ("get", "/friends", 302), ("get", "/dogs/1", 302), ("get", "/adddog", 302)])
def test_signed_out_visitors_are_turned_away(client, method, path, status):
    assert getattr(client, method)(path).status_code == status


def test_demo_only_works_when_turned_on(client, monkeypatch):
    assert b"Try the demo" not in client.get("/").data
    assert client.post("/demo").location == "/sign_in"

    monkeypatch.setitem(server.app.config, "DEMO_LOGIN", True)
    assert b"Try the demo" in client.get("/").data
    assert client.post("/demo").location == "/thebarn"
    assert client.get("/thebarn").status_code == 200


def test_logout_twice(crew):
    assert crew.get("/logout").status_code == 302
    assert crew.get("/logout").status_code == 302


# shifts

def test_dashboard_works_before_the_first_shift(no_history, crew):
    page = crew.get("/thebarn")
    assert page.status_code == 200
    assert b"No shifts yet" in page.data


def test_shift_without_support(crew, shift_id):
    assert Barncrewshift.query.filter_by(shift_id=shift_id).one().support_id is None
    assert crew.get("/addnotes/%s" % shift_id).status_code == 200


def test_shift_needs_a_date_and_time(crew):
    before = Shift.query.count()
    assert crew.post("/addnotes", data={"date": "", "time": ""}).location == "/thebarn"
    assert Shift.query.count() == before


def test_shift_notes_show_on_the_dashboard(crew, shift_id):
    crew.post("/submitnotes", data={"shift-id": shift_id, "notes": "Quiet <b>morning</b>"})
    assert b"Quiet &lt;b&gt;morning&lt;/b&gt;" in crew.get("/thebarn").data


def test_shift_page_shows_which_dogs_are_done(crew, shift_id):
    assert b'<b id="doneCount">0</b>' in crew.get("/addnotes/%s" % shift_id).data
    pupdate(crew, shift_id)
    pupdate(crew, shift_id)
    assert b'<b id="doneCount">1</b>' in crew.get("/addnotes/%s" % shift_id).data


# pupdates and dog profiles

def test_every_seeded_dog_has_a_page(crew):
    for dog in Dog.query:
        page = crew.get("/dogs/%s" % dog.dog_id)
        assert page.status_code == 200
        assert dog.dog_name in page.text
    assert crew.get("/dogs/999").status_code == 404


def test_profile_shows_pupdate(crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Good <i>girl</i>", pushups="yes", dog1="2")
    page = crew.get("/dogs/1").text
    assert "Good &lt;i&gt;girl&lt;/i&gt;" in page
    assert "Push-ups" in page
    assert "by Demo" in page
    assert "Good &lt;i&gt;girl" in crew.get("/thebarn").text


def test_activities_are_saved(no_history, crew, shift_id):
    page = crew.get("/addnotes/%s" % shift_id).data
    assert page.count(b'name="pushups"') == 15
    pupdate(crew, shift_id, pushups="yes")
    saved = Activities.query.one()
    assert (saved.pushups, saved.dogmountain) == ("yes", "no")


def test_unscored_commands_dont_lower_the_average(no_history, crew, shift_id):
    pupdate(crew, shift_id, **{name: "4" for name, _ in COMMANDS})
    assert pupdate(crew, shift_id, wait="2").status_code == 200

    skills = {s["label"]: s for s in server.get_skills(server.get_pupdates(db.session.get(Dog, 1)))}
    assert (skills["Wait"]["average"], skills["Wait"]["scores"]) == (3, [4, 2])
    assert (skills["Stay"]["average"], skills["Stay"]["scores"]) == (4, [4])


def test_friendships(no_history, crew, shift_id):
    pupdate(crew, shift_id, dog1="2")
    pupdate(crew, shift_id, dog_id=2, dog1="1", dog2="3")
    pupdate(crew, shift_id, dog1="1")
    later = crew.post("/addnotes", data={"date": "2026-12-21", "time": "09:00"}).location.rsplit("/", 1)[1]
    pupdate(crew, later, dog1="2")

    data = crew.get("/friends.json").json
    assert [dog["name"] for dog in data["dogs"]] == ["Chet", "Cooper", "Lolo"]
    assert data["friendships"] == [{"source": 1, "target": 2, "times": 2}, {"source": 2, "target": 3, "times": 1}]

    assert [dog["name"] for dog in crew.get("/friends.json?dog=1").json["dogs"]] == ["Cooper", "Lolo"]


def test_a_dog_without_pupdates(no_history, crew):
    page = crew.get("/dogs/1").text
    assert "No pupdates yet" in page
    assert "No scores yet" in page
    assert crew.get("/friends.json?dog=1").json == {"dogs": [], "friendships": []}


def test_pupdate_for_a_missing_shift(crew):
    before = Dogshift.query.count()
    assert pupdate(crew, 999).status_code == 400
    assert Dogshift.query.count() == before


# adding dogs

def test_add_dog(crew, barn):
    crew.post("/adddog", data=new_dog(), content_type="multipart/form-data")
    dog = Dog.query.filter_by(dog_name="Rex").one()
    assert dog.altered is True
    assert os.path.exists(os.path.join(barn.config["UPLOAD_FOLDER"], dog.photo))
    assert dog.photo.encode() in crew.get("/thebarn").data


@pytest.mark.parametrize("changes", [
    {"dog_name": ""}, {"dog_name": "Lolo"}, {"gender": "Gender"}, {"altered": "Altered"}, {"age": "old"},
    {"age": "nan"}, {"intake_date": ""}, {"photo": b"not an image"}])
def test_add_dog_rejects_bad_details(crew, barn, changes):
    answer = crew.post("/adddog", data=new_dog(**changes), content_type="multipart/form-data")
    assert answer.status_code == 400
    assert b'value="Mutt"' in answer.data
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert os.listdir(barn.config["UPLOAD_FOLDER"]) == []
