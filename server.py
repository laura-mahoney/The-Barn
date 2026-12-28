"""Routes for The Barn"""

import os
import secrets
import uuid
from datetime import datetime
from functools import wraps

import bcrypt
from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from jinja2 import StrictUndefined
from werkzeug.utils import secure_filename

from model import (Activities, Barncrew, Barncrewshift, Commands, Dog, Dogplaymates, Dogshift,
                   Dogshiftactivities, Dogshiftcommands, Kennel, Shift, connect_to_db, db)

app = Flask(__name__)

# Without a SECRET_KEY, a new one is made on each start, which signs everybody out
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
app.config['UPLOAD_FOLDER'] = os.path.join(APP_ROOT, 'static/images')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

app.jinja_env.undefined = StrictUndefined

# (form field, label on the chart), in the order the scores are stored
COMMANDS = [('wait', 'Wait'), ('sit', 'Sit'), ('down', 'Down'), ('drop', 'Drop'),
            ('leaveit', 'Leave It'), ('shake', 'Shake'), ('stay', 'Stay')]

COMMAND_COLORS = ["#96FFF3", "#96D7FF", "#96A2FF", "#96FFBF", "#A2FF96", "#8BFCE6", "#A1BFFF"]


# helpers
#####################################################################


def login_required(view):
    """Only let signed in crew through, and put the crew member in g.crew"""

    @wraps(view)
    def wrapped(*args, **kwargs):
        crew_id = session.get('crew_id')
        g.crew = db.session.get(Barncrew, crew_id) if crew_id else None

        if g.crew is None:
            session.pop('crew_id', None)

            if request.path in ('/dog/notes.json', '/getintakedata', '/reports.json'):
                return jsonify({'error': 'Please sign in again'}), 401

            flash("Please Sign In First", 'error')
            return redirect('/sign_in')

        return view(*args, **kwargs)

    return wrapped


def to_int(value):
    """Turn a form value into an int, or None if it is missing or not a number"""

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_by_id(model, value):
    """Find a row by an id that came from the browser, or None"""

    row_id = to_int(value)
    return db.session.get(model, row_id) if row_id is not None else None


def image_extension(file):
    """Return 'jpg' or 'png' based on what the file really contains, or None"""

    start = file.stream.read(8)
    file.stream.seek(0)

    if start.startswith(b'\xff\xd8\xff'):
        return 'jpg'
    if start == b'\x89PNG\r\n\x1a\n':
        return 'png'
    return None


# routes
#####################################################################


@app.route('/')
def index_page():
    """The Barn Homepage"""

    return render_template("homepage.html")


@app.route('/register', methods=["GET"])
def register_form():
    """ Show form for user signup."""

    return render_template("register_form.html")


@app.route('/register', methods=['POST'])
def register_process():
    """Process registration"""

    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    fname = request.form.get("fname", "").strip()
    lname = request.form.get("lname", "").strip()

    if not all([email, password, fname, lname]):
        flash("Please Complete Missing Information", 'error')
        return redirect('/register')

    # bcrypt can't hash more than 72 bytes
    if len(password.encode('utf8')) > 72:
        flash("Passwords Can Be Up To 72 Characters", 'error')
        return redirect('/register')

    if len(fname) > 20 or len(lname) > 20 or len(email) > 254:
        flash("Names Can Be Up To 20 Letters", 'error')
        return redirect('/register')

    if Barncrew.query.filter_by(email=email).first() is not None:
        flash("A User With That Email Already Exists!", 'error')
        return redirect('/register')

    hashed_password = bcrypt.hashpw(password.encode('utf8'), bcrypt.gensalt()).decode('utf8')

    db.session.add(Barncrew(email=email, password=hashed_password, fname=fname, lname=lname))
    db.session.commit()

    flash("You're Signed Up for Pupdates!", 'message')
    return redirect("/sign_in")


@app.route('/sign_in', methods=['GET'])
def sign_in_form():
    """Show login form"""

    return render_template("sign_in.html")


@app.route('/sign_in', methods=['POST'])
def sign_in_process():
    """Process login"""

    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")

    crew = Barncrew.query.filter_by(email=email).first()

    if not crew:
        flash("Barncrew Member Does Not Exist", 'error')
        return redirect("/sign_in")

    try:
        password_matches = bcrypt.checkpw(password.encode('utf8'), crew.password.encode('utf8'))
    except ValueError:
        # the stored password isn't a bcrypt hash, so it can never match
        password_matches = False

    if not password_matches:
        flash("Incorrect Password", 'error')
        return redirect("/sign_in")

    session["crew_id"] = crew.crew_id

    flash("Signed In", 'message')
    return redirect("/thebarn")


@app.route('/thebarn')
@login_required
def logged_in():
    """The dashboard: latest shift notes and all of the dogs"""

    return render_template("barn.html",
                           crew=g.crew,
                           dogs=Dog.query.order_by(Dog.dog_id).all(),
                           all_crew=Barncrew.query.order_by(Barncrew.fname).all(),
                           recent_shift=Shift.query.order_by(Shift.date_time.desc()).first())


@app.route('/logout')
def logout():
    """Log out."""

    session.pop("crew_id", None)
    flash("Logged Out", 'message')
    return redirect("/")


@app.route('/addnotes', methods=['POST'])
@login_required
def create_shift():
    """Creates a shift, then opens the page for adding notes to it"""

    try:
        date_time = datetime.strptime(request.form.get("date", "") + " " + request.form.get("time", ""),
                                      "%Y-%m-%d %H:%M")
    except ValueError:
        flash("Please Choose a Date and Time for the Shift", 'error')
        return redirect("/thebarn")

    support = get_by_id(Barncrew, request.form.get("support_id"))

    new_shift = Shift(date_time=date_time, duration=request.form.get("duration_shift") or None)
    db.session.add(new_shift)
    db.session.flush()

    db.session.add(Barncrewshift(shift_id=new_shift.shift_id,
                                 crew_id=g.crew.crew_id,
                                 support_id=support.crew_id if support else None))
    db.session.commit()

    # redirecting means that refreshing the notes page doesn't create another shift
    return redirect(url_for('shift_notes', shift_id=new_shift.shift_id))


@app.route('/addnotes/<int:shift_id>')
@login_required
def shift_notes(shift_id):
    """Page for adding pupdates and general notes to a shift"""

    shift = db.get_or_404(Shift, shift_id)

    return render_template("addnotes.html", crew=g.crew, shift=shift,
                           dogs=Dog.query.order_by(Dog.dog_id).all(), commands=COMMANDS)


@app.route("/dog/notes.json", methods=['POST'])
@login_required
def dog_form():
    """Gathers info about a dog from form and sends to database."""

    dog = get_by_id(Dog, request.form.get("dog-id"))
    shift = get_by_id(Shift, request.form.get("shift-id"))

    if dog is None or shift is None:
        return jsonify({'error': 'That dog or shift no longer exists'}), 400

    notes = request.form.get("pupdatenotes", "").strip()
    if len(notes) > 3000:
        return jsonify({'error': 'Notes can be up to 3000 characters'}), 400

    # a command that wasn't practiced has no score
    scores = {}
    for field, _ in COMMANDS:
        score = to_int(request.form.get(field))
        scores[field] = score if score in range(1, 6) else None

    playmates = []
    for field in ("dog1", "dog2"):
        playmate = get_by_id(Dog, request.form.get(field))
        if playmate and playmate.dog_id != dog.dog_id and playmate.dog_id not in playmates:
            playmates.append(playmate.dog_id)

    new_notes = Dogshift(shift_id=shift.shift_id, dog_id=dog.dog_id, notes=notes)
    new_activity = Activities(dogmountain=request.form.get("dogmountain"),
                              flirtpole=request.form.get("flirtpole"),
                              drills=request.form.get("drills"),
                              walkonleash=request.form.get("leash"),
                              pushups=request.form.get("pushups"),
                              fetch=request.form.get("fetch"))
    new_command = Commands(**scores)

    db.session.add_all([new_notes, new_activity, new_command])
    db.session.flush()

    if playmates:
        db.session.add(Dogplaymates(shift_id=shift.shift_id, dog_id=dog.dog_id,
                                    play_mate1=playmates[0],
                                    play_mate2=playmates[1] if len(playmates) > 1 else None))

    db.session.add(Dogshiftactivities(activity_id=new_activity.activity_id,
                                      dogshift_id=new_notes.dogshift_id))

    # one digit per command, with 0 for the ones that weren't scored
    db.session.add(Dogshiftcommands(commands_id=new_command.commands_id,
                                    dogshift_id=new_notes.dogshift_id,
                                    score="".join(str(scores[field] or 0) for field, _ in COMMANDS)))
    db.session.commit()

    return jsonify({"message": "Pupdate saved for " + dog.dog_name})


@app.route('/submitnotes', methods=['POST'])
@login_required
def post_notes():
    """submits general notes about the barn by updating the shift that has already been created"""

    shift = get_by_id(Shift, request.form.get('shift-id'))

    if shift is None:
        flash("That Shift No Longer Exists", 'error')
        return redirect("/thebarn")

    notes = request.form.get('notes', '').strip()
    if len(notes) > 3000:
        flash("Notes Can Be Up To 3000 Characters", 'error')
        return redirect(url_for('shift_notes', shift_id=shift.shift_id))

    shift.notes = notes
    db.session.commit()

    flash("You've Added General Barn Notes!", 'message')
    return redirect("/thebarn")


@app.route('/getintakedata', methods=['GET'])
@login_required
def get_intake():
    """A dog's profile, with its most recent pupdate"""

    dog = get_by_id(Dog, request.args.get('currentDogId'))
    if dog is None:
        return jsonify({'error': 'That dog is no longer in the barn'}), 404

    latest = (Dogshift.query.join(Shift, Dogshift.shift_id == Shift.shift_id)
              .filter(Dogshift.dog_id == dog.dog_id, Dogshift.notes != "")
              .order_by(Shift.date_time.desc(), Dogshift.dogshift_id.desc())
              .first())

    return jsonify({'dogid': dog.dog_id,
                    'name': dog.dog_name,
                    'recentnotes': latest.notes if latest else None,
                    'kennel': dog.kennel_id,
                    'breed': dog.breed,
                    'gender': dog.gender,
                    'altered': dog.altered,
                    'age': dog.age,
                    'intakedate': dog.intake_date.strftime("%B %d, %Y")})


@app.route('/reports.json', methods=['GET', 'POST'])
@login_required
def get_reports():
    """Query the database to get dog friends and dog reports """

    dog = get_by_id(Dog, request.values.get('currentDogId'))
    if dog is None:
        return jsonify({'error': 'That dog is no longer in the barn'}), 404

    # average each command over the shifts in which it was scored
    scores = [row.score for row in
              Dogshiftcommands.query.join(Dogshift, Dogshiftcommands.dogshift_id == Dogshift.dogshift_id)
              .filter(Dogshift.dog_id == dog.dog_id)
              if row.score]

    averages = []
    for i in range(len(COMMANDS)):
        scored = [int(score[i]) for score in scores if score[i:i + 1] in list("12345")]
        averages.append(round(sum(scored) / len(scored), 2) if scored else 0)

    command_data = {
        "labels": [label for _, label in COMMANDS],
        "datasets": [{
            "data": averages,
            "backgroundColor": COMMAND_COLORS,
            "hoverBackgroundColor": ["#C0C2C0"] * len(COMMANDS)
        }]
    }

    # the current dog is the first node, and every friend links back to it
    friend_ids = set()
    for playmates in Dogplaymates.query.filter_by(dog_id=dog.dog_id):
        friend_ids.update([playmates.play_mate1, playmates.play_mate2])
    friend_ids -= {None, dog.dog_id}

    friends = Dog.query.filter(Dog.dog_id.in_(friend_ids)).order_by(Dog.dog_name).all()

    dog_nodes = [{'node': d.dog_name, 'source': dog.dog_name} for d in [dog] + friends]
    dog_links = [{'source': 0, 'target': i} for i in range(1, len(dog_nodes))]

    return jsonify({'dog_nodes': dog_nodes, 'dog_links': dog_links,
                    'command_data': command_data, 'has_scores': any(averages)})


@app.route('/adddog', methods=['POST'])
@login_required
def add_dog():
    """Takes the intake form, and adds a new dog to the database"""

    def reject(message):
        flash(message, 'error')
        return redirect('/thebarn')

    dog_name = request.form.get('dog_name', '').strip()
    breed = request.form.get('breed', '').strip()
    gender = request.form.get('gender')
    altered = request.form.get('altered')

    if not dog_name or not breed or gender not in ('Female', 'Male') or altered not in ('true', 'false'):
        return reject('Please Complete Missing Information')

    if len(dog_name) > 20 or len(breed) > 60:
        return reject('That Name or Breed is Too Long')

    try:
        age = float(request.form.get('age', ''))
        intake_date = datetime.strptime(request.form.get('intake_date', ''), "%Y-%m-%d")
    except ValueError:
        return reject('Please Complete Missing Information')

    if not 0 <= age <= 40:
        return reject('Please Enter an Age Between 0 and 40')

    if Dog.query.filter_by(dog_name=dog_name).first() is not None:
        return reject('Dog Name is Taken, Please Choose Another')

    file = request.files.get('new_dog_pic')
    if file is None or file.filename == '':
        return reject('Please Upload a Photo')

    extension = image_extension(file)
    if extension is None:
        return reject('Please Upload a JPG or PNG Photo')

    # the random part keeps an upload from replacing a photo that's already there
    filename = "%s-%s.%s" % (secure_filename(dog_name) or 'dog', uuid.uuid4().hex[:8], extension)
    file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

    #creates a new kennel for the new dog
    new_kennel = Kennel(dog_door=True, size='Small', indoor=True)
    db.session.add(new_kennel)
    db.session.flush()

    db.session.add(Dog(dog_name=dog_name, breed=breed, age=age, gender=gender,
                       kennel_id=new_kennel.kennel_id, altered=altered == 'true',
                       intake_date=intake_date, dog_pic=filename))
    db.session.commit()

    flash("You've added " + dog_name + " to the barn!", 'message')
    return redirect("/thebarn")


if __name__ == '__main__':

    connect_to_db(app, os.environ.get('DATABASE_URL'))

    PORT = int(os.environ.get("PORT", 5000))

    DEBUG = "NO_DEBUG" not in os.environ

    app.run(host="0.0.0.0", port=PORT, debug=DEBUG)
