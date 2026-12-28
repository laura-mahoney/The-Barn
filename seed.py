"""Utility file to fill an empty database with the starting crew, kennels and dogs"""

import datetime
import os

import bcrypt

from model import Barncrew, Barncrewshift, Dog, Kennel, Positions, Shift, connect_to_db, db, save_pupdate
from server import app


def read_rows(path):
    """Yield the fields of each non-empty line of a |-separated file"""

    with open(path) as seed_file:
        for row in seed_file:
            row = row.strip()
            if row:
                yield row.split("|")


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


def load_dogs():
    for dog_name, kennel_id, breed, gender, altered, age, intake_date, dog_pic in read_rows("seed_data/dogs.txt"):
        intake_date = datetime.datetime.strptime(intake_date, "%d-%b-%Y")

        db.session.add(Dog(dog_name=dog_name, kennel_id=int(kennel_id), breed=breed, gender=gender,
                           altered=altered == "True", age=float(age), intake_date=intake_date, dog_pic=dog_pic))
        db.session.flush()


def load_shifts():
    """Load the shifts and pupdates that were written at the barn in 2017"""

    shift_ids = []
    for date_time, duration, crew_id, support_id, notes in read_rows("seed_data/shifts.txt"):
        shift = Shift(date_time=datetime.datetime.strptime(date_time, "%Y-%m-%d %H:%M"),
                      duration=duration, notes=notes or None)
        db.session.add(shift)
        db.session.flush()
        shift_ids.append(shift.shift_id)

        db.session.add(Barncrewshift(shift_id=shift.shift_id, crew_id=int(crew_id),
                                     support_id=int(support_id) if support_id else None))

    # scores are one digit per command, with 0 for the ones that weren't scored
    for shift_number, dog_id, activities, scores, playmates, notes in read_rows("seed_data/pupdates.txt"):
        save_pupdate(shift_id=shift_ids[int(shift_number) - 1], dog_id=int(dog_id), notes=notes,
                     activities=activities.split(","),
                     scores=[int(score) or None for score in scores],
                     playmates=[int(playmate) for playmate in playmates.split(",") if playmate])


def seed():
    """Create the tables and load everything. Returns False if there is data already."""

    db.create_all()

    if Dog.query.first() or Barncrew.query.first():
        return False

    load_positions()
    load_crew()
    load_kennel()
    load_dogs()
    load_shifts()
    db.session.commit()

    return True


if __name__ == "__main__":
    connect_to_db(app, os.environ.get('DATABASE_URL'))

    with app.app_context():
        if seed():
            print("The Barn is seeded.")
        else:
            print("The database already has data in it, so nothing was changed.")
