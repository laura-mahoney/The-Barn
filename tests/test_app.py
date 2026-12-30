import io
import os
from datetime import date, datetime, timedelta

import pytest

import seed
import server
from model import (Activity, Barncrew, Command, CommandScore, Dog, DogAlert, DogPupdate, Kennel, KennelStay, Shift,
                   ShiftCrew, ShiftPupdate, db, dog_pupdate_activity, dog_pupdate_playmate)

JPG = b"\xff\xd8\xff\xe0 a photo"


def pupdate(client, shift_id, dog_id=1, **fields):
    """Write a dog's pupdate, or change it if there is one, like the page does"""

    written = DogPupdate.query.filter_by(shift_id=shift_id, dog_id=dog_id).first()
    fields = {"pupdate-id": written.pupdate_id if written else ""} | fields
    return client.post("/dog/notes.json", data={"shift-id": shift_id, "dog-id": dog_id, **fields})


@pytest.fixture
def no_history(barn):
    """Clears the seeded shifts, for tests that count things"""

    for table in (dog_pupdate_activity, dog_pupdate_playmate):
        db.session.execute(table.delete())
    for table in (DogAlert, CommandScore, DogPupdate, ShiftPupdate, ShiftCrew, Shift):
        table.query.delete()
    db.session.commit()


def new_dog(**changes):
    photo = changes.pop("photo", JPG)
    return {"dog_name": "Rex", "breed": "Mutt", "age": "3", "gender": "Male", "altered": "true", "kennel": "3",
            "intake_date": "2026-01-01", "new_dog_pic": (io.BytesIO(photo), "photo.jpg"), **changes}


# setup

def test_seed_loads_everything_once(barn):
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert Shift.query.count() == 9
    assert DogPupdate.query.count() == 78
    assert DogAlert.query.count() == 2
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


def test_capital_letters_in_an_email_do_not_matter(client):
    details = {"email": "Me@Example.com", "password": "x", "fname": "New", "lname": "Crew"}
    client.post("/register", data=details)
    assert client.post("/register", data=details | {"email": "me@example.com"}).location == "/register"
    for email in ("me@example.com", "ME@EXAMPLE.COM"):
        assert client.post("/sign_in", data={"email": email, "password": "x"}).location == "/thebarn"


def test_register_rejects_passwords_bcrypt_cannot_hash(client):
    before = Barncrew.query.count()
    answer = client.post("/register", data={"email": "new@example.com", "password": "x" * 73,
                                            "fname": "New", "lname": "Crew"})
    assert answer.location == "/register"
    assert Barncrew.query.count() == before


@pytest.mark.parametrize("method, path, status", [
    ("get", "/thebarn", 302), ("post", "/addnotes", 302), ("get", "/addnotes/1", 302),
    ("post", "/submitnotes", 302), ("post", "/shifts/1", 302), ("post", "/adddog", 302), ("post", "/dog/notes.json", 401),
    ("get", "/friends.json", 401), ("get", "/friends", 302), ("get", "/dogs/1", 302), ("get", "/adddog", 302)])
def test_signed_out_visitors_are_turned_away(client, method, path, status):
    assert getattr(client, method)(path).status_code == status


def test_demo_is_off_by_default(client):
    assert b"Try the demo" not in client.get("/").data
    client.post("/demo")
    assert client.get("/thebarn").location == "/sign_in"


@pytest.fixture
def demo(client, monkeypatch):
    """A visitor who clicked Try the demo"""

    monkeypatch.setitem(server.app.config, "DEMO_MODE", True)
    assert b"Try the demo" in client.get("/").data
    assert client.post("/demo").location == "/thebarn"
    return client


def everything():
    return {table.name: db.session.execute(table.select()).fetchall() for table in db.metadata.sorted_tables}


def test_demo_visitors_can_look_at_everything(demo):
    for path in ("/thebarn", "/dogs/1", "/friends", "/friends.json", "/adddog", "/addnotes/1", "/shifts", "/shifts/1"):
        assert demo.get(path).status_code == 200
    assert b"nothing is saved" in demo.get("/thebarn").data


def test_demo_changes_nothing(demo, barn):
    before = everything()
    forms = {"/register": {"email": "new@example.com", "password": "x", "fname": "New", "lname": "Crew"},
             "/addnotes": {"date": "2026-01-01", "time": "09:00"},
             "/dogs/<int:dog_id>/home": {"kennel": "adopted", "date": "2026-01-01"},
             "/dogs/<int:dog_id>/alerts/<int:alert_id>": {"reason": "Changed"},
             "/shifts/<int:shift_id>": {"date": "2026-01-01", "time": "09:00"},
             "/submitnotes": {"shift-id": "1", "notes": "Changed"},
             "/dog/notes.json": {"shift-id": "1", "dog-id": "1", "pupdatenotes": "Changed"},
             "/adddog": new_dog(),
             "/sign_in": {"email": Barncrew.query.first().email, "password": "password"},
             "/demo": {}}

    # a new route that accepts changes has to be added above
    assert set(forms) == {rule.rule for rule in barn.url_map.iter_rules() if rule.methods - {"GET", "HEAD", "OPTIONS"}}

    for path, form in forms.items():
        assert demo.post(path.replace("<int:dog_id>", "1").replace("<int:shift_id>", "1")
                         .replace("<int:alert_id>", "1"), data=form).status_code in (302, 403)

    db.session.expire_all()
    assert everything() == before
    assert os.listdir(barn.config["UPLOAD_FOLDER"]) == []


def test_demo_has_no_accounts(client, monkeypatch):
    monkeypatch.setitem(server.app.config, "DEMO_MODE", True)
    client.post("/sign_in", data={"email": Barncrew.query.first().email, "password": "password"})
    with client.session_transaction() as session:
        assert "crew_id" not in session
    assert client.get("/sign_in").location == "/"
    assert client.get("/register").location == "/"


def test_demo_links_work_without_the_button(client, monkeypatch):
    monkeypatch.setitem(server.app.config, "DEMO_MODE", True)
    assert client.get("/addnotes/9").status_code == 200


def test_demo_start_shift_opens_a_past_shift(demo):
    latest = Shift.query.order_by(Shift.date_time.desc()).first().shift_id
    assert demo.post("/addnotes", data={}).location == "/addnotes/%s" % latest


def test_logout_twice(crew):
    assert crew.get("/logout").status_code == 302
    assert crew.get("/logout").status_code == 302


# shifts

def test_dashboard_works_before_the_first_shift(no_history, crew):
    page = crew.get("/thebarn")
    assert page.status_code == 200
    assert b"No shifts yet" in page.data


def test_shift_with_any_number_of_people(crew):
    me = Barncrew.query.filter_by(fname="Demo").one().crew_id
    answer = crew.post("/addnotes", data={"date": "2027-12-20", "time": "09:00", "hours": "1",
                                          "support": ["1", "2", "3", str(me), "999", "x"]})
    shift = db.session.get(Shift, int(answer.location.rsplit("/", 1)[1]))
    assert [(row.crew_id, row.role) for row in shift.crew] == [(me, "lead"), (1, "support"), (2, "support"), (3, "support")]
    assert "1 hour, by Demo C., Diana R., Tom R. and Anicka J." in crew.get("/shifts/%s" % shift.shift_id).text.replace("\xa0", " ")


def test_shift_without_support(crew, shift_id):
    assert ShiftCrew.query.filter_by(shift_id=shift_id).one().role == "lead"
    assert crew.get("/addnotes/%s" % shift_id).status_code == 200


def test_shift_needs_a_date_and_time(crew):
    before = Shift.query.count()
    assert crew.post("/addnotes", data={"date": "", "time": ""}).location == "/thebarn"
    assert Shift.query.count() == before


def test_shift_notes_show_on_the_dashboard(crew, shift_id):
    crew.post("/submitnotes", data={"shift-id": shift_id, "notes": "Quiet <b>morning</b>"})
    assert b"Quiet &lt;b&gt;morning&lt;/b&gt;" in crew.get("/thebarn").data


def test_dashboard_lists_the_dogs_still_waiting(crew, shift_id):
    page = crew.get("/thebarn")
    assert page.headers["Cache-Control"] == "no-store"
    assert "15 of 15 dogs still need a pupdate" in page.text and "Write the shift pupdate" in page.text
    link = f'href="/addnotes/{shift_id}#dog-1"'
    assert link in page.text and 'id="dog-1"' in crew.get(f"/addnotes/{shift_id}").text

    pupdate(crew, shift_id)
    page = crew.get("/thebarn").text
    assert "14 of 15 dogs still need a pupdate" in page and link not in page

    for dog in Dog.query.filter(Dog.dog_id > 2).all():
        db.session.add(DogPupdate(shift_id=shift_id, dog_id=dog.dog_id))
    db.session.commit()
    assert "1 of 15 dogs still needs a pupdate" in crew.get("/thebarn").text

    db.session.add(DogPupdate(shift_id=shift_id, dog_id=2))
    db.session.commit()
    crew.post("/submitnotes", data={"shift-id": shift_id, "notes": "All good"})
    page = crew.get("/thebarn").text
    assert "Every dog has a pupdate" in page and "Write the shift pupdate" not in page


def test_adopted_dogs_are_not_waiting(crew, shift_id):
    crew.post("/dogs/1/home", data={"kennel": "adopted", "date": "2027-01-01"})
    page = crew.get("/thebarn").text
    assert "14 of 14 dogs" in page and "#dog-1\"" not in page


def test_shift_page_shows_which_dogs_are_done(crew, shift_id):
    assert b'<b id="doneCount">0</b>' in crew.get("/addnotes/%s" % shift_id).data
    pupdate(crew, shift_id)
    assert b'<b id="doneCount">1</b>' in crew.get("/addnotes/%s" % shift_id).data


# pupdates and dog profiles

def test_past_shifts(crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Learned to wait", **{"score-1": "4", "activity": "6", "playmate": "2"})
    crew.post("/submitnotes", data={"shift-id": shift_id, "notes": "Out of towels"})

    everything = crew.get("/shifts").data
    assert b"December 20, 2027" in everything and b"Out of towels" in everything and b"December 27, 2026" in everything
    assert everything.index(b"December 20, 2027") < everything.index(b"December 27, 2026")

    page = crew.get("/shifts/%s" % shift_id).text
    for words in ("Learned to wait", "Wait 4", "Fetch", "Played with", "Out of towels"):
        assert words in page

    assert crew.get("/shifts/9999").status_code == 404
    for shift in Shift.query:
        assert crew.get("/shifts/%s" % shift.shift_id).status_code == 200


def test_past_shifts_before_the_first_shift(no_history, crew):
    assert b"No shifts yet" in crew.get("/shifts").data


def test_every_seeded_dog_has_a_page(crew):
    for dog in Dog.query:
        page = crew.get("/dogs/%s" % dog.dog_id)
        assert page.status_code == 200
        assert dog.dog_name in page.text
    assert crew.get("/dogs/999").status_code == 404


def test_profile_shows_pupdate(crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Good <i>girl</i>", activity="5", playmate="2")
    page = crew.get("/dogs/1").text
    assert "Good &lt;i&gt;girl&lt;/i&gt;" in page
    assert "Push-ups" in page
    assert "by Demo\xa0C." in page
    assert "Good &lt;i&gt;girl" in crew.get("/thebarn").text


def test_a_pupdate_can_be_changed(no_history, crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Shy", **{"activity": ["1", "5"], "playmate": ["2", "3", "4"], "score-1": "2",
                                                   "score-2": "3"})
    page = crew.get("/addnotes/%s" % shift_id).text
    assert ">Shy</textarea>" in page
    assert page.count("checked") == 15 * 7 + 5

    pupdate(crew, shift_id, pupdatenotes="Braver", **{"activity": "5", "playmate": ["3", "1"], "score-1": "4"})
    saved = DogPupdate.query.one()
    assert saved.notes == "Braver"
    assert [activity.label for activity in saved.activities] == ["Push-ups"]
    assert [dog.dog_id for dog in saved.playmates] == [3]
    assert saved.scores_by_command == {1: 4}


def test_two_people_cannot_replace_each_others_pupdate(crew, shift_id):
    pupdate(crew, shift_id, pupdatenotes="Mine")
    answer = pupdate(crew, shift_id, pupdatenotes="Yours", **{"pupdate-id": ""})
    assert answer.status_code == 409 and "Somebody else" in answer.json["error"]
    assert DogPupdate.query.filter_by(shift_id=shift_id).one().notes == "Mine"


def test_shift_pupdate_can_be_changed_and_emptied(crew, shift_id):
    for notes, saved in (("Out of towels", ["Out of towels"]), ("Got towels", ["Got towels"]), ("  ", [])):
        crew.post("/submitnotes", data={"shift-id": shift_id, "notes": notes})
        db.session.expire_all()
        assert [row.notes for row in ShiftPupdate.query.filter_by(shift_id=shift_id)] == saved


def test_new_activities_and_commands_join_the_form(crew, shift_id):
    db.session.add_all([Activity(label="Swimming"), Command(label="Roll over")])
    db.session.commit()
    page = crew.get("/addnotes/%s" % shift_id).text
    assert page.count("Swimming") == page.count("Roll over") == 15


def test_unscored_commands_dont_lower_the_average(no_history, crew, shift_id):
    pupdate(crew, shift_id, **{"score-%s" % i: "4" for i in range(1, 8)})
    later = int(crew.post("/addnotes", data={"date": "2027-12-21", "time": "09:00"}).location.rsplit("/", 1)[1])
    assert pupdate(crew, later, **{"score-1": "2", "score-2": "9"}).status_code == 200

    skills = {s["label"]: s for s in server.get_skills(db.session.get(Dog, 1))}
    assert (skills["Wait"]["average"], skills["Wait"]["scores"]) == (3, [4, 2])
    assert (skills["Stay"]["average"], skills["Stay"]["scores"]) == (4, [4])


def test_friendships(no_history, crew, shift_id):
    pupdate(crew, shift_id, playmate="2")
    pupdate(crew, shift_id, dog_id=2, playmate=["1", "3"])
    later = int(crew.post("/addnotes", data={"date": "2027-12-21", "time": "09:00"}).location.rsplit("/", 1)[1])
    pupdate(crew, later, playmate="2")

    data = crew.get("/friends.json").json
    assert [dog["name"] for dog in data["dogs"]] == ["Chet", "Cooper", "Lolo"]
    assert data["friendships"] == [{"source": 1, "target": 2, "times": 2}, {"source": 2, "target": 3, "times": 1}]

    assert [dog["name"] for dog in crew.get("/friends.json?dog=1").json["dogs"]] == ["Cooper", "Lolo"]


def test_a_dog_without_pupdates(no_history, crew):
    page = crew.get("/dogs/1").text
    assert "No pupdates yet" in page
    assert "No scores yet" in page
    assert crew.get("/friends.json?dog=1").json == {"dogs": [], "friendships": [], "alerts": []}


# dogs to keep apart

def test_reporting_and_clearing_an_alert(no_history, crew, shift_id):
    pupdate(crew, shift_id, playmate="2")
    answer = pupdate(crew, shift_id, dog_id=2, clash="1", **{"what-happened": "Growled over a toy"})
    assert answer.json["alerts"] == [{"dog": 1, "name": "Lolo"}]

    alert = DogAlert.query.one()
    assert (alert.dog_a_id, alert.dog_b_id, alert.shift_id) == (1, 2, shift_id)
    for path in ("/thebarn", "/dogs/1", "/dogs/2", "/friends", "/shifts/%s" % shift_id, "/addnotes/%s" % shift_id):
        assert "Growled over a toy" in crew.get(path).text
    assert "Keep apart from" in crew.get("/dogs/1").text

    # the friendship is still there, for the page to draw in red
    data = crew.get("/friends.json").json
    assert [(pair["source"], pair["target"]) for pair in data["alerts"]] == [(1, 2)]
    assert len(data["friendships"]) == 1
    assert len(crew.get("/friends.json?dog=2").json["alerts"]) == 1
    assert crew.get("/friends.json?dog=3").json["alerts"] == []

    # it isn't cleared without a reason, or from the page of a dog that isn't part of it
    clear = "/dogs/%s/alerts/%s"
    crew.post(clear % (1, alert.alert_id), data={"reason": "  "})
    assert crew.post(clear % (3, alert.alert_id), data={"reason": "Fine now"}).status_code == 404
    db.session.expire_all()
    assert DogAlert.query.one().cleared_on is None

    crew.post(clear % (1, alert.alert_id), data={"reason": "Walked together"})
    crew.post(clear % (1, alert.alert_id), data={"reason": "Too late"})
    db.session.expire_all()
    alert = DogAlert.query.one()
    assert (alert.cleared_on, alert.cleared_reason, alert.clearer.fname) == (date(2028, 1, 1), "Walked together", "Demo")
    page = crew.get("/dogs/2").text
    assert "Keep apart from" not in page and "January 1, 2028: Demo C. cleared it. Walked together" in page
    assert crew.get("/friends.json").json["alerts"] == []

    # and it can happen again
    assert pupdate(crew, shift_id, clash="2", **{"what-happened": "Again"}).status_code == 200
    assert DogAlert.query.count() == 2


@pytest.mark.parametrize("fields, status", [
    ({"clash": "2"}, 400), ({"clash": "2", "what-happened": " "}, 400), ({"what-happened": "Growled"}, 400),
    ({"clash": "1", "what-happened": "Growled at itself"}, 400), ({"clash": "2", "what-happened": "x" * 501}, 400)])
def test_an_alert_needs_another_dog_and_what_happened(no_history, crew, shift_id, fields, status):
    assert pupdate(crew, shift_id, **fields).status_code == status
    # nothing is half saved
    assert DogAlert.query.count() == DogPupdate.query.count() == 0


def test_the_barn_page_only_warns_about_dogs_that_live_here(crew):
    assert "Spot kept pinning Toby" in crew.get("/thebarn").text
    crew.post("/dogs/14/home", data={"kennel": "adopted", "date": "2027-01-01"})
    assert "Spot kept pinning Toby" not in crew.get("/thebarn").text
    # it still counts if Toby comes back
    crew.post("/dogs/14/home", data={"kennel": "3", "date": "2027-02-01"})
    assert "Spot kept pinning Toby" in crew.get("/thebarn").text


def test_two_dogs_have_one_alert_at_a_time(no_history, crew, shift_id):
    pupdate(crew, shift_id, clash=["2", "3"], **{"what-happened": "Growled"})
    assert DogAlert.query.count() == 2
    # several alerts share one box, each with its own details to open
    page = crew.get("/dogs/1").text
    assert "Keep Lolo apart from" in page and page.count("<dialog") == page.count("data-opens") == 2
    answer = pupdate(crew, shift_id, dog_id=2, clash="1", **{"what-happened": "Growled"})
    assert answer.status_code == 409 and "already an alert" in answer.json["error"]
    assert DogAlert.query.count() == 2


def test_pupdate_for_a_missing_shift(crew):
    before = DogPupdate.query.count()
    assert pupdate(crew, 999).status_code == 400
    assert DogPupdate.query.count() == before


# kennels and adoption

def test_moving_adopting_and_bringing_back(crew, shift_id):
    def change(kennel, day):
        crew.post("/dogs/1/home", data={"kennel": kennel, "date": day})
        db.session.expire_all()
        dog = db.session.get(Dog, 1)
        return dog.kennel and dog.kennel.kennel_id, dog.adopted_on and dog.adopted_on.isoformat(), len(dog.stays)

    assert change("5", "2027-01-10") == (5, None, 2)
    # refused: too early, the same kennel, no such kennel, no date
    for kennel, day in (("6", "2027-01-09"), ("5", "2027-02-01"), ("99", "2027-02-01"), ("6", "")):
        assert change(kennel, day) == (5, None, 2)

    assert change("adopted", "2027-03-01") == (None, "2027-03-01", 2)
    assert change("adopted", "2027-03-02") == (None, "2027-03-01", 2)
    assert b"Adopted" in crew.get("/dogs/1").data and b"Adopted" in crew.get("/thebarn").data

    # it's not on the form for a later shift, but it still is for one from when it lived here
    assert b"How did Lolo do?" not in crew.get("/addnotes/%s" % shift_id).data
    assert b"How did Lolo do?" in crew.get("/addnotes/1").data

    assert change("5", "2027-04-01") == (5, None, 3)
    assert b"How did Lolo do?" in crew.get("/addnotes/%s" % shift_id).data


def test_ages_keep_up_with_today(monkeypatch):
    class Today(date):
        @classmethod
        def today(cls):
            return date(2026, 3, 10)

    monkeypatch.setattr(server, "date", Today)
    ages = {(2026, 3, 9): "1 month", (2026, 1, 11): "1 month", (2026, 1, 10): "2 months", (2025, 3, 11): "11 months",
            (2025, 3, 10): "1 year", (2024, 3, 11): "1 year", (2024, 3, 10): "2 years", (2012, 11, 5): "13 years"}
    assert {born: server.format_age(date(*born)) for born in ages} == ages


def test_starting_dates_follow_today(no_tables, monkeypatch):
    monkeypatch.setattr(seed, "yesterday", lambda: date(2031, 3, 1))
    db.create_all()
    assert seed.seed()
    newest = Shift.query.order_by(Shift.date_time.desc()).first()
    assert newest.date_time == datetime(2031, 3, 1, 22, 30)
    assert db.session.get(Dog, 1).intake_date == date(2031, 1, 8)
    assert db.session.get(Dog, 1).birth_date == date(2027, 3, 1)


@pytest.mark.parametrize("utc, newest_day", [
    ((2027, 7, 2, 1), date(2027, 6, 30)),       # still the evening of July 1 in America
    ((2027, 7, 2, 18), date(2027, 7, 1))])
def test_the_newest_shift_is_never_in_the_future(monkeypatch, utc, newest_day):
    monkeypatch.undo()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(*utc, tzinfo=tz)

    monkeypatch.setattr(seed.datetime, "datetime", Clock)
    assert seed.yesterday() == newest_day


def test_starting_ages_are_right_on_any_day(barn, monkeypatch):
    class Today(date):
        @classmethod
        def today(cls):
            return seed.LAST_DAY + moved + timedelta(days=days_later)

    monkeypatch.setattr(server, "date", Today)
    births = [dog.birth_date for dog in Dog.query.order_by(Dog.dog_id)]
    ages = [
        "4 years", "5 years", "3 years", "2 years", "3 months", "2 years", "3 years", "3 years", "6 months", "4 years",
        "6 years", "3 years", "3 months", "3 months", "3 months"]

    # four years of days takes in every month and a leap year
    for days_later in (1, 2):
        for moved in map(timedelta, range(4 * 366)):
            assert [server.format_age(birth + moved) for birth in births] == ages, Today.today()

    # nobody arrived before being born, or was written about before arriving
    assert all(dog.birth_date < dog.intake_date for dog in Dog.query)
    assert all(row.dog.intake_date <= row.shift.date_time.date() for row in DogPupdate.query)


def test_coming_back_keeps_the_first_intake_date(crew):
    crew.post("/dogs/1/home", data={"kennel": "adopted", "date": "2027-01-10"})
    crew.post("/dogs/1/home", data={"kennel": "5", "date": "2027-02-10"})
    db.session.expire_all()
    assert db.session.get(Dog, 1).intake_date == date(2026, 11, 5)


def test_last_names_are_never_shown(crew):
    pages = "".join(crew.get(path).text for path in ("/thebarn", "/shifts", "/shifts/9", "/addnotes/9", "/dogs/1")).replace("\xa0", " ")
    assert "Valerie R." in pages and "Jackie X." in pages and "R.." not in pages
    for member in Barncrew.query:
        assert f"{member.fname} {member.lname}" not in pages


# mistakes and odd input

@pytest.mark.parametrize("when", ["2062-12-28", "0001-01-01", "2028-01-03", "soon"])
def test_a_shift_date_has_to_be_likely(crew, when):
    assert crew.post("/addnotes", data={"date": when, "time": "09:00"}).location == "/thebarn"
    assert crew.post("/shifts/1", data={"date": when, "time": "09:00"}).location == "/shifts/1"
    assert Shift.query.count() == 9 and db.session.get(Shift, 1).date_time.year == 2026


def test_a_shift_can_be_corrected(crew):
    page = crew.get("/shifts/1").text
    assert 'value="2026-11-11"' in page and 'value="17:00"' in page and "Delete this" not in page
    crew.post("/shifts/1", data={"date": "2026-11-10", "time": "16:30", "hours": "2"})
    db.session.expire_all()
    shift = db.session.get(Shift, 1)
    assert (shift.date_time.isoformat(), shift.hours) == ("2026-11-10T16:30:00", 2)
    assert crew.post("/shifts/999", data={}).status_code == 404


def test_only_an_empty_shift_can_be_deleted(crew, shift_id):
    assert "Delete this empty shift" in crew.get(f"/shifts/{shift_id}").text
    pupdate(crew, shift_id)
    assert "Delete this" not in crew.get(f"/shifts/{shift_id}").text
    crew.post(f"/shifts/{shift_id}", data={"action": "delete"})
    assert db.session.get(Shift, shift_id)

    DogPupdate.query.filter_by(shift_id=shift_id).delete()
    db.session.commit()
    assert crew.post(f"/shifts/{shift_id}", data={"action": "delete"}).location == "/shifts"
    db.session.expire_all()
    assert db.session.get(Shift, shift_id) is None


def test_numbers_too_big_for_the_database(crew, shift_id):
    big = "9" * 23
    for path in ("/dogs/", "/shifts/", "/addnotes/"):
        assert crew.get(path + big).status_code == 404
    assert crew.get("/friends.json?dog=" + big).status_code == 200
    assert pupdate(crew, shift_id, playmate=[big]).status_code == 200
    assert crew.post("/dog/notes.json", data={"shift-id": big, "dog-id": big}).status_code == 400
    assert crew.post("/dogs/1/home", data={"kennel": big, "date": "2027-01-01"}).status_code == 302
    assert crew.post("/addnotes", data={"date": "2027-01-01", "time": "09:00", "support": [big]}).status_code == 302


def test_null_characters_are_refused(crew, shift_id):
    answer = pupdate(crew, shift_id, pupdatenotes="a\0b")
    assert answer.status_code == 400 and "error" in answer.json


def test_errors_have_a_way_back(client, crew, monkeypatch):
    page = crew.get("/nope")
    assert page.status_code == 404 and "Nothing here" in page.text and 'href="/thebarn"' in page.text

    def crash():
        raise RuntimeError("secret detail")

    monkeypatch.setattr(server, "get_latest_shift", crash)
    monkeypatch.setitem(server.app.config, "PROPAGATE_EXCEPTIONS", False)
    page = crew.get("/thebarn")
    assert page.status_code == 500 and "Something went wrong" in page.text and "secret detail" not in page.text


def test_a_photo_can_be_too_big(crew, monkeypatch):
    monkeypatch.setitem(server.app.config, "MAX_CONTENT_LENGTH", 1000)
    answer = crew.post("/adddog", data=new_dog(photo=JPG + b"0" * 2000), content_type="multipart/form-data")
    assert answer.status_code == 413 and "too big" in answer.text


def test_an_adopted_dog_is_not_still_at_the_barn(crew):
    assert "At the barn since" in crew.get("/dogs/1").text
    crew.post("/dogs/1/home", data={"kennel": "adopted", "date": "2027-01-10"})
    page = crew.get("/dogs/1").text
    assert "At the barn since" not in page and "Came to the barn" in page


def test_security_headers(client):
    headers = client.get("/", headers={"X-Forwarded-Proto": "https"}).headers
    assert headers["X-Frame-Options"] == "DENY" and headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" in headers
    assert "Strict-Transport-Security" not in client.get("/").headers


# adding dogs

def test_add_dog(crew, barn):
    crew.post("/adddog", data=new_dog(), content_type="multipart/form-data")
    dog = Dog.query.filter_by(dog_name="Rex").one()
    assert dog.altered is True
    assert dog.kennel.kennel_id == 3
    assert (dog.intake_date.isoformat(), dog.birth_date.isoformat()) == ("2026-01-01", "2023-01-01")
    assert os.path.exists(os.path.join(barn.config["UPLOAD_FOLDER"], dog.photo))
    assert dog.photo.encode() in crew.get("/thebarn").data


@pytest.mark.parametrize("changes", [
    {"dog_name": ""}, {"dog_name": "Lolo"}, {"gender": "Gender"}, {"altered": "Altered"}, {"age": "old"},
    {"age": "nan"}, {"kennel": ""}, {"intake_date": ""}, {"dog_name": "LOLO"},
    {"intake_date": "2099-01-01"}, {"intake_date": "0001-01-01"}, {"kennel": "9" * 23}, {"photo": b"not an image"}])
def test_add_dog_rejects_bad_details(crew, barn, changes):
    answer = crew.post("/adddog", data=new_dog(**changes), content_type="multipart/form-data")
    assert answer.status_code == 400
    assert b'value="Mutt"' in answer.data
    assert Dog.query.count() == 15
    assert Kennel.query.count() == 12
    assert os.listdir(barn.config["UPLOAD_FOLDER"]) == []
