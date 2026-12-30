"""The Barn's database

A pupdate exists at two levels: a shift_pupdate is about the barn as a whole, and a dog_pupdate is about
one dog. Each shift has at most one shift_pupdate, and at most one dog_pupdate per dog.

Changing a table here also needs a migration in migrations/versions.
"""

import os
import sqlite3

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, Engine, Index, MetaData, UniqueConstraint, event, func, text

# every constraint gets a predictable name, so migrations can refer to it
db = SQLAlchemy(metadata=MetaData(naming_convention={
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}))


@event.listens_for(Engine, "connect")
def check_foreign_keys(connection, _):
    """SQLite ignores foreign keys unless each connection asks for them. PostgreSQL always checks them."""

    if isinstance(connection, sqlite3.Connection):
        connection.execute("PRAGMA foreign_keys = ON")


################### People ###################

class Positions(db.Model):
    """A crew member's position at the rescue"""

    __tablename__ = "positions"

    pos_code = db.Column(db.String(10), primary_key=True)


class Barncrew(db.Model):
    """A volunteer or staff member"""

    __tablename__ = "barncrew"
    # so nobody gets a second account by typing a capital letter
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    crew_id = db.Column(db.Integer, primary_key=True)
    fname = db.Column(db.String(20), nullable=False)
    lname = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    phone = db.Column(db.String(20))
    password = db.Column(db.String(200), nullable=False)
    pos_code = db.Column(db.ForeignKey("positions.pos_code"))

    @property
    def short_name(self):
        """First name and last initial, which is how crew see each other"""

        return f"{self.fname} {self.lname[0]}."


################### Dogs and kennels ###################

class Kennel(db.Model):
    """A kennel. Dogs can share one."""

    __tablename__ = "kennel"

    kennel_id = db.Column(db.Integer, primary_key=True)
    dog_door = db.Column(db.Boolean, default=True, nullable=False)
    size = db.Column(db.String(10), nullable=False)
    indoor = db.Column(db.Boolean, default=True, nullable=False)


class Dog(db.Model):
    """A dog, whether it still lives at the barn or has been adopted"""

    __tablename__ = "dog"
    __table_args__ = (CheckConstraint("gender IN ('Female', 'Male')", name="gender"),)

    dog_id = db.Column(db.Integer, primary_key=True)
    dog_name = db.Column(db.String(20), nullable=False)
    breed = db.Column(db.String(60), nullable=False)
    gender = db.Column(db.String(10), nullable=False)
    altered = db.Column(db.Boolean, nullable=False)
    # usually worked out from a guess at the dog's age when it arrived
    birth_date = db.Column(db.Date, nullable=False)
    dog_pic = db.Column(db.String(200), nullable=False)

    # newest first
    stays = db.relationship("KennelStay", back_populates="dog", cascade="all, delete-orphan",
                            order_by="KennelStay.start_date.desc(), KennelStay.stay_id.desc()")

    @property
    def photo(self):
        """Photo's file name inside static/images (seeded rows store the whole path)"""

        return os.path.basename(self.dog_pic)

    @property
    def intake_date(self):
        """The day the dog first came to the barn"""

        return self.stays[-1].start_date if self.stays else None

    @property
    def kennel(self):
        """The kennel the dog lives in now, or None"""

        return next((stay.kennel for stay in self.stays if stay.end_date is None), None)

    @property
    def adopted_on(self):
        """The day the dog was adopted, or None if it lives at the barn"""

        return self.stays[0].end_date if self.stays and self.stays[0].end_reason == "adopted" else None

    @classmethod
    def at_barn_on(cls, day):
        """Condition for dogs that lived at the barn on a day"""

        return cls.stays.any((KennelStay.start_date <= day)
                             & (KennelStay.end_date.is_(None) | (KennelStay.end_date >= day)))


# Lolo and LOLO would be the same dog
Index("uq_dog_dog_name_any_case", func.lower(Dog.dog_name), unique=True)


class KennelStay(db.Model):
    """One dog in one kennel, from one day to another. A stay without an end is where the dog lives now."""

    __tablename__ = "kennel_stay"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ends_after_start"),
        CheckConstraint("end_reason IN ('moved', 'adopted')", name="end_reason"),
        CheckConstraint("(end_date IS NULL) = (end_reason IS NULL)", name="end_has_reason"),
        # a dog can only live in one kennel at a time
        Index("uq_kennel_stay_current", "dog_id", unique=True,
              postgresql_where=text("end_date IS NULL"), sqlite_where=text("end_date IS NULL")))

    stay_id = db.Column(db.Integer, primary_key=True)
    dog_id = db.Column(db.ForeignKey("dog.dog_id"), nullable=False, index=True)
    kennel_id = db.Column(db.ForeignKey("kennel.kennel_id"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    end_reason = db.Column(db.String(10))

    dog = db.relationship("Dog", back_populates="stays")
    kennel = db.relationship("Kennel")


################### Shifts ###################

class Shift(db.Model):
    """One visit to the barn by one or more crew members"""

    __tablename__ = "shift"
    __table_args__ = (CheckConstraint("hours > 0", name="hours"),)

    shift_id = db.Column(db.Integer, primary_key=True)
    date_time = db.Column(db.DateTime, nullable=False, index=True)
    hours = db.Column(db.Integer)

    # 'lead' sorts before 'support'
    crew = db.relationship("ShiftCrew", order_by="ShiftCrew.role, ShiftCrew.crew_id", cascade="all, delete-orphan")
    pupdate = db.relationship("ShiftPupdate", uselist=False, cascade="all, delete-orphan")
    dog_pupdates = db.relationship("DogPupdate", back_populates="shift", cascade="all, delete-orphan")

    @property
    def crew_names(self):
        return [worked.member.short_name for worked in self.crew]


class ShiftCrew(db.Model):
    """Links a shift to everyone who worked it"""

    __tablename__ = "shift_crew"
    __table_args__ = (
        CheckConstraint("role IN ('lead', 'support')", name="role"),
        # one person leads each shift
        Index("uq_shift_crew_lead", "shift_id", unique=True,
              postgresql_where=text("role = 'lead'"), sqlite_where=text("role = 'lead'")))

    shift_id = db.Column(db.ForeignKey("shift.shift_id"), primary_key=True)
    crew_id = db.Column(db.ForeignKey("barncrew.crew_id"), primary_key=True, index=True)
    role = db.Column(db.String(10), nullable=False)

    member = db.relationship("Barncrew")


################### Pupdates about the whole barn ###################

class ShiftPupdate(db.Model):
    """What a shift's crew wrote about the barn as a whole"""

    __tablename__ = "shift_pupdate"

    # sharing the shift's key is what limits a shift to one
    shift_id = db.Column(db.ForeignKey("shift.shift_id"), primary_key=True)
    notes = db.Column(db.String(3000), nullable=False)


################### Pupdates about one dog ###################

class Activity(db.Model):
    """Something a dog can do on a shift. Adding a row adds it to the pupdate form."""

    __tablename__ = "activity"

    activity_id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(30), unique=True, nullable=False)


class Command(db.Model):
    """Something a dog can learn. Adding a row adds it to the pupdate form."""

    __tablename__ = "command"

    command_id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(30), unique=True, nullable=False)


dog_pupdate_activity = db.Table(
    "dog_pupdate_activity",
    db.Column("pupdate_id", db.ForeignKey("dog_pupdate.pupdate_id"), primary_key=True),
    db.Column("activity_id", db.ForeignKey("activity.activity_id"), primary_key=True, index=True))

# Who the pupdate's dog played with. dog_id repeats the pupdate's dog so that the check can compare the two,
# and the two-column foreign key keeps the copy true.
dog_pupdate_playmate = db.Table(
    "dog_pupdate_playmate",
    db.Column("pupdate_id", db.Integer, primary_key=True),
    db.Column("dog_id", db.Integer, nullable=False),
    db.Column("playmate_id", db.ForeignKey("dog.dog_id"), primary_key=True, index=True),
    db.ForeignKeyConstraint(["pupdate_id", "dog_id"], ["dog_pupdate.pupdate_id", "dog_pupdate.dog_id"]),
    CheckConstraint("playmate_id <> dog_id", name="not_itself"))


class DogPupdate(db.Model):
    """How one dog did during one shift"""

    __tablename__ = "dog_pupdate"
    __table_args__ = (UniqueConstraint("shift_id", "dog_id"),
                      # lets dog_pupdate_playmate point at a pupdate and its dog together
                      UniqueConstraint("pupdate_id", "dog_id"))

    pupdate_id = db.Column(db.Integer, primary_key=True)
    shift_id = db.Column(db.ForeignKey("shift.shift_id"), nullable=False)
    dog_id = db.Column(db.ForeignKey("dog.dog_id"), nullable=False, index=True)
    notes = db.Column(db.String(3000), nullable=False, default="")

    shift = db.relationship("Shift", back_populates="dog_pupdates")
    dog = db.relationship("Dog")
    activities = db.relationship("Activity", secondary=dog_pupdate_activity, order_by="Activity.activity_id")
    playmates = db.relationship("Dog", secondary=dog_pupdate_playmate, order_by="Dog.dog_name")
    scores = db.relationship("CommandScore", cascade="all, delete-orphan", order_by="CommandScore.command_id")

    @property
    def scores_by_command(self):
        return {row.command_id: row.score for row in self.scores}

    def record(self, notes, activity_ids, scores, playmate_ids):
        """Replace everything written in this pupdate. scores is {command_id: 1 to 5}."""

        self.notes = notes
        self.activities = Activity.query.filter(Activity.activity_id.in_(activity_ids)).all()
        self.playmates = Dog.query.filter(Dog.dog_id.in_(playmate_ids), Dog.dog_id != self.dog_id).all()

        old = {row.command_id: row for row in self.scores}
        for command_id, score in scores.items():
            if command_id in old:
                old[command_id].score = score
            else:
                self.scores.append(CommandScore(command_id=command_id, score=score))
        for command_id in old.keys() - scores.keys():
            self.scores.remove(old[command_id])


class CommandScore(db.Model):
    """How well a dog did one command. A command that wasn't practiced has no row."""

    __tablename__ = "command_score"
    __table_args__ = (CheckConstraint("score BETWEEN 1 AND 5", name="score"),)

    pupdate_id = db.Column(db.ForeignKey("dog_pupdate.pupdate_id"), primary_key=True)
    command_id = db.Column(db.ForeignKey("command.command_id"), primary_key=True, index=True)
    score = db.Column(db.Integer, nullable=False)

    command = db.relationship("Command")


################### Dogs that don't get along ###################

class DogAlert(db.Model):
    """Two dogs that should be kept apart, because of something that happened on a shift.

    A person always reports it and a person always clears it. It's never worked out from who has played together.
    """

    __tablename__ = "dog_alert"
    __table_args__ = (
        # the lower id goes first, so a pair can't be written down both ways. Also stops a dog paired with itself.
        CheckConstraint("dog_a_id < dog_b_id", name="one_way_round"),
        CheckConstraint("what_happened <> '' AND cleared_reason <> ''", name="not_blank"),
        CheckConstraint("(cleared_on IS NULL) = (cleared_by IS NULL) AND (cleared_on IS NULL) = (cleared_reason IS NULL)",
                        name="cleared_completely"),
        # once an alert is cleared, the same two dogs can get a new one
        Index("uq_dog_alert_active", "dog_a_id", "dog_b_id", unique=True,
              postgresql_where=text("cleared_on IS NULL"), sqlite_where=text("cleared_on IS NULL")))

    alert_id = db.Column(db.Integer, primary_key=True)
    dog_a_id = db.Column(db.ForeignKey("dog.dog_id"), nullable=False, index=True)
    dog_b_id = db.Column(db.ForeignKey("dog.dog_id"), nullable=False, index=True)
    shift_id = db.Column(db.ForeignKey("shift.shift_id"), nullable=False, index=True)
    what_happened = db.Column(db.String(500), nullable=False)
    # empty while the dogs still have to be kept apart
    cleared_on = db.Column(db.Date)
    cleared_by = db.Column(db.ForeignKey("barncrew.crew_id"), index=True)
    cleared_reason = db.Column(db.String(500))

    dog_a = db.relationship("Dog", foreign_keys=dog_a_id)
    dog_b = db.relationship("Dog", foreign_keys=dog_b_id)
    shift = db.relationship("Shift")
    clearer = db.relationship("Barncrew")

    def other(self, dog_id):
        """The dog that a dog has to be kept apart from"""

        return self.dog_b if dog_id == self.dog_a_id else self.dog_a


################### Connecting ###################

def database_uri(uri=None):
    """The address to connect to: the one given, or else a local PostgreSQL database"""

    uri = uri or 'postgresql:///thebarn'

    # Heroku hands out postgres:// addresses, which SQLAlchemy no longer accepts
    if uri.startswith('postgres://'):
        uri = uri.replace('postgres://', 'postgresql://', 1)

    return uri


def connect_to_db(app, db_uri=None):
    """Connect the database to Flask app."""

    app.config['SQLALCHEMY_DATABASE_URI'] = database_uri(db_uri)
    db.init_app(app)
