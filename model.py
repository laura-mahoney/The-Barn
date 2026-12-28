"""Database functions for thebarn database"""

import os
from flask_sqlalchemy import SQLAlchemy


db = SQLAlchemy()

# (column, label) pairs. Scores are stored in the order of COMMANDS.
ACTIVITIES = [('dogmountain', 'Dog mountain'), ('flirtpole', 'Flirt pole'), ('drills', 'Drills'),
              ('walkonleash', 'Walk on leash'), ('pushups', 'Push-ups'), ('fetch', 'Fetch')]

COMMANDS = [('wait', 'Wait'), ('sit', 'Sit'), ('down', 'Down'), ('drop', 'Drop'),
            ('leaveit', 'Leave it'), ('shake', 'Shake'), ('stay', 'Stay')]

################### Barncrew, Positions, Dog, Kennel, Shift ###################

class Barncrew(db.Model):
    """Creates Barn Crew Member"""

    __tablename__ = "barncrew"

    def __repr__(self):
        return "<Crew ID: crew_id=%s First Name: fname=%s>" % (self.crew_id, self.fname)

    crew_id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    fname = db.Column(db.String(20), nullable=False)
    lname = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    password = db.Column(db.String(200), nullable=False)
    pos_code = db.Column(db.String(10), db.ForeignKey("positions.pos_code")) 



class Positions(db.Model):

    __tablename__="positions"

    def __repr__(self):
        return "<Position ID: pos_id=%s>" % (self.pos_code)

    pos_code = db.Column(db.String(10), primary_key=True)



class Dog(db.Model):
    """Creates dogs in the barn"""
    
    __tablename__ = "dog"

    def __repr__(self):
        return "<Dog ID: dog_id=%s Dog Name: dog_name=%s>" % (self.dog_id, self.dog_name)

    dog_id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    dog_name = db.Column(db.String(20), nullable=True) 
    kennel_id = db.Column(db.Integer, db.ForeignKey("kennel.kennel_id"), nullable=False)
    breed = db.Column(db.String(60), nullable=False)
    gender = db.Column(db.String(10), nullable=False)
    altered = db.Column(db.Boolean, nullable=False)
    age = db.Column(db.Float, nullable=False)
    intake_date = db.Column(db.DateTime, nullable=False)
    dog_pic = db.Column(db.String(200), nullable=False)


    kennel = db.relationship('Kennel', backref='dogs')

    @property
    def photo(self):
        """Photo's file name inside static/images (seeded rows store the whole path)"""

        return os.path.basename(self.dog_pic)


class Kennel(db.Model):
    """Prepares kennels for dogs"""

    __tablename__ = "kennel"

    def __repr__(self):
        return "<Kennel ID: kennel_id=%s>" % (self.kennel_id)

    kennel_id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    dog_door = db.Column(db.Boolean, default=True, nullable=False) #boolean DEFAULT true NOT NULL
    size = db.Column(db.String(10), nullable=False)
    indoor = db.Column(db.Boolean, default=True, nullable=False) #boolean DEFAULT true NOT NULL



class Shift(db.Model):
    """Creates a shift object with"""

    __tablename__ = "shift"

    def __repr__(self):
        return "<Shift ID: shift_id=%s Date: date_time=%s>" % (self.shift_id, self.date_time)

    shift_id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    date_time = db.Column(db.DateTime, nullable=False)
    duration = db.Column(db.String(20), nullable=True)
    notes = db.Column(db.String(3000), nullable=True)

""" General notes will remain null because they don't get added until the submit button gets hit"""

################### Barn and Dog Shift Relationships ###################

class Barncrewshift(db.Model):
    """Creates a shift/volunteer object"""

    __tablename__ = "barncrewshift"

    def __repr__(self):
        return "<Shift ID: shift_id=%s Crew ID: crew_id=%s>" % (self.shift_id, self.crew_id)

    bc_id = db.Column(db.Integer, autoincrement=True, primary_key=True, nullable=False)
    shift_id = db.Column(db.Integer, db.ForeignKey("shift.shift_id"), nullable=False)
    crew_id = db.Column(db.Integer, db.ForeignKey("barncrew.crew_id"), nullable=False)
    support_id = db.Column(db.Integer, db.ForeignKey("barncrew.crew_id"), nullable=True)


    bcshift = db.relationship('Shift', backref='crew')


class Dogshift(db.Model):
    """Creates a shift/dog object-about invididual dog during a specific shift"""

    __tablename__ = "dogshift"

    def __repr__(self):
        return "<Shift ID: shift_id=%s Dog ID: dog_id=%s>" % (self.shift_id, self.dog_id)

    dogshift_id = db.Column(db.Integer, autoincrement=True, primary_key=True, nullable=False)
    shift_id = db.Column(db.Integer, db.ForeignKey("shift.shift_id"), nullable=False)
    dog_id = db.Column(db.Integer, db.ForeignKey("dog.dog_id"), nullable=False)
    notes = db.Column(db.String(3000), nullable=False)


    shift = db.relationship('Shift', backref='dog')
    dog = db.relationship('Dog')


################### Activities and Commands ###################

class Activities(db.Model):
    """Creates an activities object for tracking individual dog activities as boolean data"""

    __tablename__ = "activities"

    def __repr__(self):
        return "<Activity ID: activity_id=%s>" % (self.activity_id)

    activity_id = db.Column(db.Integer, autoincrement=True, primary_key=True, nullable=False)
    dogmountain = db.Column(db.String(20), default=False, nullable=True)
    flirtpole = db.Column(db.String(20), default=False, nullable=True)
    drills = db.Column(db.String(20), default=False, nullable=True)
    walkonleash = db.Column(db.String(20), default=False, nullable=True)
    pushups = db.Column(db.String(20), default=False, nullable=True)
    fetch = db.Column(db.String(20), default=False, nullable=True)

    dsactivities = db.relationship('Dogshiftactivities')


class Commands(db.Model):
    """ Creates a commands object for tracking command skill progress on a scale from 1 to 5"""

    __tablename__ = "commands"

    def __repr__(self):
        return "<Commands ID: commands_id=%s>" % (self.commands_id)

    commands_id = db.Column(db.Integer, autoincrement=True, primary_key=True, nullable=False)
    wait = db.Column(db.Integer, nullable=True)
    sit = db.Column(db.Integer, nullable=True)
    down = db.Column(db.Integer, nullable=True)
    drop = db.Column(db.Integer, nullable=True)
    leaveit = db.Column(db.Integer, nullable=True)
    shake = db.Column(db.Integer, nullable=True)
    stay = db.Column(db.Integer, nullable=True)

    dscommands = db.relationship('Dogshiftcommands', back_populates='command')


################### DogShift Activities and Commands ###################

class Dogshiftcommands(db.Model):
    """Links a dog to commands learned during a specific shift"""

    __tablename__ = "dogshiftcommands"
    
    def __repr__(self):
        return "<DSCommands ID: dscommands_id=%s>" % (self.dscommands_id)

    dscommands_id = db.Column(db.Integer, primary_key=True)
    commands_id = db.Column(db.Integer, db.ForeignKey('commands.commands_id'), nullable=False)
    dogshift_id = db.Column(db.Integer, db.ForeignKey("dogshift.dogshift_id"), nullable=False)
    score = db.Column(db.String(10), nullable=True)

    dogshift = db.relationship('Dogshift', backref='dogshiftcommand')

    command = db.relationship('Commands', back_populates='dscommands')

class Dogshiftactivities(db.Model):
    """ """

    __tablename__ = "dogshiftactivities"
    
    def __repr__(self):
        return "<DSActivities ID: dsactivities_id=%s>" % (self.dsactivities_id)

    dsactivities_id = db.Column(db.Integer, primary_key=True, nullable=False)
    activity_id = db.Column(db.Integer, db.ForeignKey("activities.activity_id"), nullable=True)
    dogshift_id = db.Column(db.Integer, db.ForeignKey("dogshift.dogshift_id"), nullable=False)

    dog = db.relationship('Dogshift')


################### Dogplaymates ###################

class Dogplaymates(db.Model):
    """creates play groups as objects out of dog friends"""
    
    __tablename__ = "dogplaymates"

    def __repr__(self):
        return "<Dog ID: dog_id=%s Playmate1: play_mate1=%s Playmate2: play_mate2=%s>" % (self.dog_id, self.play_mate1, self.play_mate2)

    id = db.Column(db.Integer, db.Sequence('dogplaymates_id_seq'), primary_key=True)
    shift_id = db.Column(db.Integer, db.ForeignKey("shift.shift_id"), nullable=False)
    dog_id = db.Column(db.Integer, db.ForeignKey("dog.dog_id"), nullable=False)
    play_mate1 = db.Column(db.Integer, db.ForeignKey("dog.dog_id"), nullable=True)
    play_mate2 = db.Column(db.Integer, db.ForeignKey("dog.dog_id"), nullable=True)


def save_pupdate(shift_id, dog_id, notes="", activities=(), scores=(), playmates=()):
    """Add everything one pupdate records. The caller commits.

    activities: names from ACTIVITIES that the dog did
    scores: a score from 1 to 5, or None, for each of COMMANDS
    playmates: up to two dog ids
    """

    dogshift = Dogshift(shift_id=shift_id, dog_id=dog_id, notes=notes)
    activity = Activities(**{name: "yes" if name in activities else "no" for name, _ in ACTIVITIES})
    command = Commands(**{name: score for (name, _), score in zip(COMMANDS, scores)})
    db.session.add_all([dogshift, activity, command])
    db.session.flush()

    db.session.add(Dogshiftactivities(activity_id=activity.activity_id, dogshift_id=dogshift.dogshift_id))
    db.session.add(Dogshiftcommands(commands_id=command.commands_id, dogshift_id=dogshift.dogshift_id,
                                    score="".join(str(score or 0) for score in scores)))

    if playmates:
        db.session.add(Dogplaymates(shift_id=shift_id, dog_id=dog_id, play_mate1=playmates[0],
                                    play_mate2=playmates[1] if len(playmates) > 1 else None))


def connect_to_db(app, db_uri=None):
    """Connect the database to Flask app."""

    db_uri = db_uri or 'postgresql:///thebarn'

    # Heroku hands out postgres:// addresses, which SQLAlchemy no longer accepts
    if db_uri.startswith('postgres://'):
        db_uri = db_uri.replace('postgres://', 'postgresql://', 1)

    # Configure to use database.
    app.config['SQLALCHEMY_DATABASE_URI'] = db_uri
    app.config['SQLALCHEMY_ECHO'] = False
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.app = app
    db.init_app(app)
