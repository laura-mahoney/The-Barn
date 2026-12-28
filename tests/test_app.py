import io
import os

import pytest

import seed
from model import Activities, Barncrew, Barncrewshift, Dog, Dogshift, Kennel, Shift, db

COMMANDS = ["wait", "sit", "down", "drop", "leaveit", "shake", "stay"]
JPG = b"\xff\xd8\xff\xe0 a photo"


def pupdate(client, shift_id, dog_id=1, **fields):
    return client.post("/dog/notes.json", data={"shift-id": shift_id, "dog-id": dog_id, **fields})


def report(client, dog_id=1):
    answer = client.post("/reports.json", data={"currentDogId": dog_id})
    assert answer.status_code == 200
    return answer.json


def new_dog(**changes):
    photo = changes.pop("photo", JPG)
    return {"dog_name": "Rex", "breed": "Mutt", "age": "3", "gender": "Male", "altered": "true",
            "intake_date": "2026-01-01", "new_dog_pic": (io.BytesIO(photo), "photo.jpg"), **changes}


# setup

def test_seed_loads_everything_once(barn):
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert Shift.query.count() == 1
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
    ("get", "/getintakedata?currentDogId=1", 401), ("get", "/reports.json?currentDogId=1", 401)])
def test_signed_out_visitors_are_turned_away(client, method, path, status):
    assert getattr(client, method)(path).status_code == status


def test_logout_twice(crew):
    assert crew.get("/logout").status_code == 302
    assert crew.get("/logout").status_code == 302


# shifts

def test_dashboard_works_before_the_first_shift(crew):
    Shift.query.delete()
    db.session.commit()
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


# pupdates and dog profiles

def test_profile_shows_latest_pupdate(crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Good girl")
    profile = crew.get("/getintakedata?currentDogId=1").json
    assert (profile["name"], profile["recentnotes"]) == ("Lolo", "Good girl")
    assert crew.get("/getintakedata?currentDogId=999").status_code == 404


def test_push_ups_are_saved(crew, shift_id):
    page = crew.get("/addnotes/%s" % shift_id).data
    assert page.count(b'name="pushups"') == 15
    pupdate(crew, shift_id, pushups="yes", dogmountain="no")
    saved = Activities.query.one()
    assert (saved.pushups, saved.dogmountain) == ("yes", "no")


def test_unscored_commands_dont_lower_the_average(crew, shift_id):
    pupdate(crew, shift_id, **dict.fromkeys(COMMANDS, "4"))
    assert pupdate(crew, shift_id, wait="2").status_code == 200

    data = report(crew)["command_data"]
    assert data["labels"][0] == "Wait"
    assert data["datasets"][0]["data"] == [3, 4, 4, 4, 4, 4, 4]


def test_friend_graph(crew, shift_id):
    pupdate(crew, shift_id, dog1="2")
    pupdate(crew, shift_id, dog1="2", dog2="3")
    pupdate(crew, shift_id, dog1="1")

    data = report(crew)
    assert [node["node"] for node in data["dog_nodes"]] == ["Lolo", "Chet", "Cooper"]
    assert data["dog_links"] == [{"source": 0, "target": 1}, {"source": 0, "target": 2}]
    assert data["has_scores"] is False


def test_report_for_a_dog_without_pupdates(crew):
    data = report(crew)
    assert len(data["dog_nodes"]) == 1
    assert data["has_scores"] is False


def test_pupdate_for_a_missing_shift(crew):
    assert pupdate(crew, 999).status_code == 400
    assert Dogshift.query.count() == 0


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
    crew.post("/adddog", data=new_dog(**changes), content_type="multipart/form-data")
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert os.listdir(barn.config["UPLOAD_FOLDER"]) == []
