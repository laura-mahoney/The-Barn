"""Brings the database's tables up to date, then fills it with the starting data if it's empty"""

import datetime
import os

import bcrypt
import sqlalchemy as sa
from alembic import command as alembic
from alembic.config import Config

from model import (Activity, Barncrew, Command, Dog, DogAlert, DogPupdate, Kennel, KennelStay, Positions, Shift,
                   ShiftCrew, ShiftPupdate, connect_to_db, db)
from server import app

# the day of the newest shift in seed_data
LAST_DAY = datetime.date(2026, 12, 27)


def read_rows(path):
    """Yield the fields of each non-empty line of a |-separated file"""

    with open(path) as seed_file:
        for row in seed_file:
            row = row.strip()
            if row:
                yield row.split("|")


def update_tables(engine):
    """Run the migrations this database hasn't had yet"""

    config = Config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "alembic.ini"))

    with engine.connect() as connection:
        sqlite = engine.dialect.name == "sqlite"

        # rebuilding a SQLite table drops it for a moment, which foreign keys would forbid
        if sqlite:
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            connection.commit()

        try:
            # without this, SQLite would keep the first half of an upgrade that fails
            if sqlite:
                connection.exec_driver_sql("BEGIN")

            config.attributes["connection"] = connection
            tables = sa.inspect(connection).get_table_names()

            # a database from before there were migrations already has the original tables
            if "dogshift" in tables and "alembic_version" not in tables:
                alembic.stamp(config, "0001")

            alembic.upgrade(config, "head")
            connection.commit()
        finally:
            connection.rollback()
            if sqlite:
                connection.exec_driver_sql("PRAGMA foreign_keys = ON")


def load_activities_and_commands():
    """The migrations add these too, so only add what's missing"""

    for table, labels in ((Activity, ["Dog mountain", "Flirt pole", "Drills", "Walk on leash", "Push-ups", "Fetch"]),
                          (Command, ["Wait", "Sit", "Down", "Drop", "Leave it", "Shake", "Stay"])):
        for label in labels:
            if table.query.filter_by(label=label).first() is None:
                db.session.add(table(label=label))
                db.session.flush()


def load_positions():
    for pos_code in ['mgmt', 'admin', 'volunteer']:
        db.session.add(Positions(pos_code=pos_code))

    db.session.flush()


def load_crew():
    for fname, lname, email, phone, password, pos_code in read_rows("seed_data/barncrew.txt"):
        hashed_password = bcrypt.hashpw(password.encode('utf8'), bcrypt.gensalt()).decode('utf8')

        db.session.add(Barncrew(fname=fname, lname=lname, email=email, phone=phone,
                                password=hashed_password, pos_code=pos_code))

        # one at a time, so crew ids follow the order of the file
        db.session.flush()


def load_kennel():
    for dog_door, size, indoor in read_rows("seed_data/kennel.txt"):
        db.session.add(Kennel(dog_door=dog_door == "True", size=size, indoor=indoor == "True"))

        # one at a time, so kennel ids follow the order of the file
        db.session.flush()


def yesterday():
    """The day to put the newest shift on"""

    # hosts keep UTC, where it's already tomorrow during an American evening. The 12 hours keep a shift from
    # being in the future there.
    now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=12)
    return now.date() - datetime.timedelta(days=1)


def load_dogs(moved):
    for dog_name, kennel_id, breed, gender, altered, birth_date, intake_date, dog_pic in read_rows("seed_data/dogs.txt"):
        db.session.add(Dog(dog_name=dog_name, breed=breed, gender=gender,
                           altered=altered == "True", birth_date=datetime.date.fromisoformat(birth_date) + moved, dog_pic=dog_pic,
                           stays=[KennelStay(kennel_id=int(kennel_id),
                                             start_date=datetime.date.fromisoformat(intake_date) + moved)]))
        db.session.flush()


def load_shifts(moved):
    """Load the shifts and pupdates that were written at the barn in 2017"""

    shift_ids = []
    for date_time, hours, crew_id, support_ids, notes in read_rows("seed_data/shifts.txt"):
        shift = Shift(date_time=datetime.datetime.strptime(date_time, "%Y-%m-%d %H:%M") + moved, hours=int(hours),
                      crew=[ShiftCrew(crew_id=int(crew_id), role="lead")]
                      + [ShiftCrew(crew_id=int(i), role="support") for i in support_ids.split(",") if i],
                      pupdate=ShiftPupdate(notes=notes) if notes else None)
        db.session.add(shift)
        db.session.flush()
        shift_ids.append(shift.shift_id)

    # 'walkonleash' stands for 'Walk on leash'
    activities = {row.label.lower().replace(" ", "").replace("-", ""): row.activity_id for row in Activity.query}
    commands = [row.command_id for row in Command.query.order_by(Command.command_id)]

    # scores are one digit per command, with 0 for the ones that weren't scored
    for shift_number, dog_id, done, scores, playmates, notes in read_rows("seed_data/pupdates.txt"):
        pupdate = DogPupdate(shift_id=shift_ids[int(shift_number) - 1], dog_id=int(dog_id))
        pupdate.record(notes=notes,
                       activity_ids=[activities[name] for name in done.split(",") if name],
                       scores={command: int(score) for command, score in zip(commands, scores) if score != "0"},
                       playmate_ids=[int(playmate) for playmate in playmates.split(",") if playmate])
        db.session.add(pupdate)

    # unlike the pupdates, these are made up: nobody wrote down which dogs clashed in 2017
    for shift_number, dog_a, dog_b, what_happened, cleared_on, cleared_by, reason in read_rows("seed_data/alerts.txt"):
        db.session.add(DogAlert(shift_id=shift_ids[int(shift_number) - 1], dog_a_id=int(dog_a), dog_b_id=int(dog_b),
                                what_happened=what_happened, cleared_reason=reason or None,
                                cleared_on=datetime.date.fromisoformat(cleared_on) + moved if cleared_on else None,
                                cleared_by=int(cleared_by) if cleared_by else None))


def seed():
    """Load everything into empty tables. Returns False if there is data already."""

    if Dog.query.first() or Barncrew.query.first():
        return False

    load_activities_and_commands()
    load_positions()
    load_crew()
    load_kennel()

    # every date moves by the same number of days, so the newest shift was yesterday and the dogs keep their ages
    moved = yesterday() - LAST_DAY
    load_dogs(moved)
    load_shifts(moved)
    db.session.commit()

    return True


if __name__ == "__main__":
    connect_to_db(app, os.environ.get('DATABASE_URL'))

    with app.app_context():
        update_tables(db.engine)

        if seed():
            print("The Barn is seeded.")
        else:
            print("The tables are up to date. There was already data, so no starting data was added.")
