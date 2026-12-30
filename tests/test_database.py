"""The rules the database enforces, the migrations, and the example queries in the README"""

import os
import re
from datetime import date, datetime

import pytest
import sqlalchemy as sa
from alembic import command as alembic
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

import seed
from model import (Activity, Barncrew, Command, CommandScore, Dog, DogAlert, DogPupdate, KennelStay, Shift, ShiftCrew,
                   ShiftPupdate, db, dog_pupdate_playmate)


# rules

@pytest.mark.parametrize("row", [
    lambda: DogPupdate(shift_id=1, dog_id=1),                                             # a second one for this shift
    lambda: ShiftPupdate(shift_id=1, notes="Another"),
    lambda: DogPupdate(shift_id=1, dog_id=999),                                           # no such dog
    lambda: CommandScore(pupdate_id=1, command_id=99, score=3),                          # no such command
    lambda: ShiftCrew(shift_id=1, crew_id=5, role="lead"),                                # a second lead
    lambda: ShiftCrew(shift_id=1, crew_id=5, role="boss"),
    lambda: KennelStay(dog_id=1, kennel_id=2, start_date=date(2026, 1, 1)),               # in two kennels at once
    lambda: KennelStay(dog_id=1, kennel_id=2, start_date=date(2016, 1, 2), end_date=date(2016, 1, 1),
                       end_reason="moved"),
    lambda: KennelStay(dog_id=1, kennel_id=2, start_date=date(2016, 1, 1), end_date=date(2016, 1, 2)),  # no reason
    lambda: Shift(date_time=datetime(2026, 1, 1), hours=0),
    lambda: DogAlert(dog_a_id=2, dog_b_id=1, shift_id=1, what_happened="Growled"),        # the wrong way round
    lambda: DogAlert(dog_a_id=1, dog_b_id=1, shift_id=1, what_happened="Growled"),        # itself
    lambda: DogAlert(dog_a_id=9, dog_b_id=14, shift_id=1, what_happened="Growled"),       # already has an alert
    lambda: DogAlert(dog_a_id=1, dog_b_id=2, shift_id=1, what_happened=""),
    lambda: DogAlert(dog_a_id=1, dog_b_id=2, shift_id=1, what_happened="Growled", cleared_on=date(2026, 1, 1)),
    lambda: DogAlert(dog_a_id=1, dog_b_id=2, shift_id=1, what_happened="Growled", cleared_on=date(2026, 1, 1),
                     cleared_by=1, cleared_reason=""),
    lambda: Activity(label="Fetch"),
    lambda: Barncrew(fname="A", lname="B", email="Capital@example.com", password="x"),
    lambda: Dog(dog_name="LOLO", breed="Mutt", gender="Male", altered=True, birth_date=date(2026, 1, 1), dog_pic="a.jpg"),
])
def test_the_database_refuses(barn, row):
    db.session.add(row())
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_scores_stay_between_1_and_5(barn):
    db.session.execute(sa.update(CommandScore).values(score=5))
    with pytest.raises(IntegrityError):
        db.session.execute(sa.update(CommandScore).values(score=6))
    db.session.rollback()


def test_a_dog_cannot_be_its_own_playmate(barn):
    written = DogPupdate.query.first()
    others = {"pupdate_id": written.pupdate_id}
    for row in ({"dog_id": written.dog_id, "playmate_id": written.dog_id},           # itself
                {"dog_id": written.dog_id + 1, "playmate_id": written.dog_id}):      # itself, with a false dog_id
        with pytest.raises(IntegrityError):
            db.session.execute(dog_pupdate_playmate.insert().values(others | row))
        db.session.rollback()


# migrations

def test_migrations_build_the_same_tables_as_the_models(no_tables):
    seed.update_tables(no_tables)
    with no_tables.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), db.metadata) == []

    # that comparison leaves out checks, which rebuilding a SQLite table could lose
    checks = {check["name"] for table in db.metadata.tables for check in sa.inspect(no_tables).get_check_constraints(table)}
    assert checks == {str(rule.name) for table in db.metadata.tables.values() for rule in table.constraints
                      if isinstance(rule, sa.CheckConstraint)}

    # running them again changes nothing, and the starting data still fits
    seed.update_tables(no_tables)
    assert seed.seed() is True
    assert (Activity.query.count(), Command.query.count()) == (6, 7)


def old_tables(engine):
    """The original tables, as they were before there were migrations"""

    with engine.connect() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        alembic.upgrade(config, "0001")
        connection.execute(sa.text("DROP TABLE alembic_version"))
        connection.commit()

    tables = sa.MetaData()
    tables.reflect(engine)
    return tables.tables


# how far the starting data was moved to bring it into 2026
MOVED = datetime(2026, 12, 27) - datetime(2017, 3, 31)


def load_2017(engine):
    """Fill the original tables from the 2017 dump"""

    tables = old_tables(engine)
    with open("seed_data/thebarn-2017.sql") as dump:
        blocks = {name: (columns.replace('"', "").split(", "), rows.splitlines()) for name, columns, rows in
                  re.findall(r"^COPY (\w+) \((.*?)\) FROM stdin;\n(.*?)^\\\.$", dump.read(), re.S | re.M)}

    def value(column, words):
        if words == r"\N":
            return None
        kind = column.type.python_type
        if kind is bool:
            return words == "t"
        return datetime.fromisoformat(words) if kind is datetime else kind(words)

    with engine.begin() as connection:
        for table in sa.inspect(engine).get_sorted_table_and_fkc_names():
            name = table[0]
            if name in blocks and blocks[name][1]:
                columns, rows = blocks[name]
                rows = [{c: value(tables[name].c[c], words) for c, words in zip(columns, row.split("\t"))}
                        for row in rows]
                # there were no photos yet
                connection.execute(tables[name].insert(), [row | {"dog_pic": ""} if name == "dog" else row for row in rows])
        connection.execute(sa.text("ALTER TABLE dog DROP COLUMN dog_pic"))


def summary():
    """{(shift, dog): what was recorded}, without the notes"""

    return {(p.shift.date_time, p.dog_id): ([a.label for a in p.activities], {d.dog_id for d in p.playmates},
                                            p.scores_by_command) for p in DogPupdate.query}


def test_the_2017_database_keeps_everything(no_tables):
    load_2017(no_tables)
    with no_tables.connect() as connection:
        count = {name: connection.scalar(sa.text("SELECT count(*) FROM " + name))
                 for name in ("shift", "dog", "barncrew")}
        written = connection.scalar(sa.text("SELECT count(*) FROM (SELECT DISTINCT shift_id, dog_id FROM dogshift) d"))
        notes = {row.notes for row in connection.execute(sa.text("SELECT notes FROM dogshift")) if row.notes}
        shift_notes = connection.scalar(sa.text("SELECT count(*) FROM shift WHERE notes <> ''"))

    seed.update_tables(no_tables)

    migrated = summary()
    lolo = Dog.query.filter_by(dog_name="Lolo").one()
    assert (lolo.birth_date, lolo.intake_date, lolo.kennel.kennel_id) == (date(2012, 11, 5), date(2016, 11, 5), 1)
    assert len(migrated) >= written > 0
    assert Shift.query.count() == count["shift"] and Dog.query.count() == count["dog"]
    assert ShiftPupdate.query.count() == shift_notes > 0
    for note in notes:
        assert DogPupdate.query.filter(DogPupdate.notes.contains(note, autoescape=True)).first()
    assert all(dog.kennel for dog in Dog.query)
    assert all(os.path.exists("static/images/" + dog.photo) for dog in Dog.query)
    assert all(shift.hours for shift in Shift.query)

    # the starting data was copied from this dump by hand, so the two should agree, apart from the dates
    db.session.remove()
    db.drop_all()
    db.create_all()
    assert seed.seed()
    seeded = summary()
    assert len(seeded) == 78
    assert {(when, dog): migrated.get((when - MOVED, dog)) for when, dog in seeded} == seeded


def test_migrating_two_pupdates_for_one_dog(no_tables):
    tables = old_tables(no_tables)
    with no_tables.begin() as connection:
        def add(table, **values):
            connection.execute(tables[table].insert().values(**values))

        add("barncrew", crew_id=1, fname="A", lname="B", email="a@example.com", password="x")
        add("kennel", kennel_id=1, dog_door=True, size="Small", indoor=True)
        for i, name in enumerate(("Rex", "Pip", "Moe"), 1):
            add("dog", dog_id=i, dog_name=name, kennel_id=1, breed="Mutt", gender="Male", altered=True, age=2,
                intake_date=datetime(2026, 1, 1), dog_pic=name + ".jpg")
        add("shift", shift_id=1, date_time=datetime(2026, 2, 1), duration="Duration")
        # nobody else on the shift but the same person listed twice
        add("barncrewshift", shift_id=1, crew_id=1, support_id=1)
        for i, (notes, digits, mate) in enumerate((("First", "4400000", 2), ("Second", "0300000", 3)), 1):
            add("dogshift", dogshift_id=i, shift_id=1, dog_id=1, notes=notes)
            add("commands", commands_id=i)
            add("dogshiftcommands", commands_id=i, dogshift_id=i, score=digits)
            add("dogplaymates", shift_id=1, dog_id=1, play_mate1=mate, play_mate2=1)

    seed.update_tables(no_tables)
    pupdate = DogPupdate.query.one()
    assert pupdate.notes == "First\n\nSecond"
    assert list(pupdate.scores_by_command.values()) == [4, 3]
    assert [dog.dog_name for dog in pupdate.playmates] == ["Moe", "Pip"]
    assert [(row.crew_id, row.role) for row in pupdate.shift.crew] == [(1, "lead")]
    assert pupdate.shift.hours is None
    assert (pupdate.dog.birth_date, pupdate.dog.intake_date) == (date(2024, 1, 2), date(2026, 1, 1))


def test_a_length_that_makes_no_sense_stops_the_migration(no_tables):
    tables = old_tables(no_tables)
    with no_tables.begin() as connection:
        connection.execute(tables["shift"].insert().values(date_time=datetime(2026, 2, 1), duration="ages"))
    with pytest.raises(ValueError, match="ages"):
        seed.update_tables(no_tables)
    assert "dogshift" in sa.inspect(no_tables).get_table_names()


def test_names_that_only_differ_in_capitals_stop_the_migration(no_tables):
    tables = old_tables(no_tables)
    with no_tables.begin() as connection:
        for i, email in enumerate(("a@example.com", "A@example.com"), 1):
            connection.execute(tables["barncrew"].insert().values(crew_id=i, fname="A", lname="B", email=email, password="x"))
    before = set(sa.inspect(no_tables).get_table_names())
    with pytest.raises(ValueError, match="A@example.com"):
        seed.update_tables(no_tables)
    assert set(sa.inspect(no_tables).get_table_names()) == before    # not left half done

    with no_tables.begin() as connection:
        connection.execute(sa.text("UPDATE barncrew SET email = 'B@Example.com' WHERE crew_id = 2"))
    seed.update_tables(no_tables)
    assert {member.email for member in Barncrew.query} == {"a@example.com", "b@example.com"}


# the README

def test_readme_queries(barn):
    with open("README.md") as readme:
        queries = re.findall(r"```sql\n(.*?)```", readme.read(), re.S)
    assert len(queries) == 3
    for query in queries:
        assert db.session.execute(sa.text(query)).fetchall()
