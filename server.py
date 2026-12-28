"""Routes for The Barn"""

import os
import secrets
import uuid
from collections import Counter
from datetime import datetime
from functools import wraps

import bcrypt
from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from jinja2 import StrictUndefined
from werkzeug.utils import secure_filename

from model import (ACTIVITIES, COMMANDS, Activities, Barncrew, Barncrewshift, Dog, Dogplaymates, Dogshift,
                   Dogshiftactivities, Dogshiftcommands, Kennel, Shift, connect_to_db, db, save_pupdate)

app = Flask(__name__)

# Without a SECRET_KEY, a new one is made on each start, which signs everybody out
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
app.config['UPLOAD_FOLDER'] = os.path.join(APP_ROOT, 'static/images')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

app.jinja_env.undefined = StrictUndefined

# Other sites can't submit forms with a crew member's session
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# Lets visitors look around as the first crew member, without an account
app.config['DEMO_LOGIN'] = 'DEMO_LOGIN' in os.environ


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

            if request.path.endswith('.json'):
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


@app.template_filter('day')
def format_day(date):
    return f"{date:%B} {date.day}, {date.year}"


@app.template_filter('clock')
def format_time(date):
    return f"{date.hour % 12 or 12}:{date:%M} {'am' if date.hour < 12 else 'pm'}"


@app.template_filter('age')
def format_age(years):
    if years < 1:
        months = max(1, round(years * 12))
        return f"{months} month{'s' if months != 1 else ''}"
    return f"{years:g} year{'s' if years != 1 else ''}"


def get_pupdates(dog):
    """Everything recorded about a dog, newest shift first"""

    crew = {member.crew_id: member.fname for member in Barncrew.query}
    names = {d.dog_id: d for d in Dog.query}
    played = {}
    for row in Dogplaymates.query.filter_by(dog_id=dog.dog_id):
        played.setdefault(row.shift_id, []).extend(
            names[i] for i in (row.play_mate1, row.play_mate2) if i in names and i != dog.dog_id)

    rows = (db.session.query(Dogshift, Shift, Activities, Dogshiftcommands)
            .join(Shift, Dogshift.shift_id == Shift.shift_id)
            .outerjoin(Dogshiftactivities, Dogshiftactivities.dogshift_id == Dogshift.dogshift_id)
            .outerjoin(Activities, Activities.activity_id == Dogshiftactivities.activity_id)
            .outerjoin(Dogshiftcommands, Dogshiftcommands.dogshift_id == Dogshift.dogshift_id)
            .filter(Dogshift.dog_id == dog.dog_id)
            .order_by(Shift.date_time.desc(), Dogshift.dogshift_id.desc()))

    return [{'date': shift.date_time,
             'crew': [crew[c.crew_id] for c in shift.crew if c.crew_id in crew],
             'notes': dogshift.notes,
             'activities': [label for name, label in ACTIVITIES if done and getattr(done, name) == 'yes'],
             'playmates': list(dict.fromkeys(played.get(shift.shift_id, []))),
             'scores': scored.score if scored and scored.score else ''}
            for dogshift, shift, done, scored in rows]


def get_skills(pupdates):
    """For each command: the average score, and the points of a line showing every score over time"""

    skills = []
    for i, (_, label) in enumerate(COMMANDS):
        scores = [int(p['scores'][i]) for p in reversed(pupdates) if p['scores'][i:i + 1] in tuple('12345')]
        if scores:
            step = 100 / max(1, len(scores) - 1)
            skills.append({'label': label,
                           'average': round(sum(scores) / len(scores), 1),
                           'scores': scores,
                           'line': " ".join(f"{n * step:.1f},{28 - score * 5}" for n, score in enumerate(scores))})
    return skills


# routes
#####################################################################


@app.route('/')
def index_page():
    """The Barn Homepage"""

    return render_template("homepage.html")


@app.route('/demo', methods=['POST'])
def demo_sign_in():
    """Sign a visitor in as the first crew member, if the demo is turned on"""

    crew = Barncrew.query.order_by(Barncrew.crew_id).first() if app.config['DEMO_LOGIN'] else None
    if crew is None:
        flash("The demo isn't available right now", 'error')
        return redirect('/sign_in')

    session['crew_id'] = crew.crew_id
    return redirect('/thebarn')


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

    # the first note we meet for each dog is its latest
    latest_notes = {}
    for dogshift in (Dogshift.query.join(Shift, Dogshift.shift_id == Shift.shift_id)
                     .filter(Dogshift.notes != "")
                     .order_by(Shift.date_time.desc(), Dogshift.dogshift_id.desc())):
        latest_notes.setdefault(dogshift.dog_id, dogshift.notes)

    return render_template("barn.html",
                           crew=g.crew,
                           dogs=Dog.query.order_by(Dog.dog_name).all(),
                           latest_notes=latest_notes,
                           all_crew=Barncrew.query.order_by(Barncrew.fname).all(),
                           recent_shift=Shift.query.order_by(Shift.date_time.desc()).first(),
                           noted_shift=Shift.query.filter(Shift.notes != "")
                           .order_by(Shift.date_time.desc()).first())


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

    done = {row.dog_id for row in Dogshift.query.filter_by(shift_id=shift.shift_id)}

    return render_template("addnotes.html", crew=g.crew, shift=shift, done=done,
                           dogs=Dog.query.order_by(Dog.dog_name).all(),
                           activities=ACTIVITIES, commands=COMMANDS)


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
    scores = [to_int(request.form.get(name)) for name, _ in COMMANDS]
    scores = [score if score in range(1, 6) else None for score in scores]

    playmates = []
    for field in ("dog1", "dog2"):
        playmate = get_by_id(Dog, request.form.get(field))
        if playmate and playmate.dog_id != dog.dog_id and playmate.dog_id not in playmates:
            playmates.append(playmate.dog_id)

    save_pupdate(shift_id=shift.shift_id, dog_id=dog.dog_id, notes=notes, scores=scores, playmates=playmates,
                 activities=[name for name, _ in ACTIVITIES if request.form.get(name) == "yes"])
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


@app.route('/dogs/<int:dog_id>')
@login_required
def dog_page(dog_id):
    """A dog's profile: skills, friends and every pupdate"""

    dog = db.get_or_404(Dog, dog_id)
    pupdates = get_pupdates(dog)

    return render_template("dog.html", dog=dog, pupdates=pupdates, skills=get_skills(pupdates))


@app.route('/friends')
@login_required
def friends_page():
    """The whole barn's friendships"""

    return render_template("friends.html")


@app.route('/friends.json')
@login_required
def friends_data():
    """Dogs, and how many shifts each pair has played in. ?dog=1 keeps only that dog and its friends."""

    only = to_int(request.args.get('dog'))

    # both dogs' pupdates can mention the same session, so count each pair once per shift
    sessions = set()
    for row in Dogplaymates.query:
        for friend in {row.play_mate1, row.play_mate2} - {None, row.dog_id}:
            sessions.add((row.shift_id, *sorted((row.dog_id, friend))))

    pairs = Counter((a, b) for _, a, b in sessions)

    if only is not None:
        pairs = {pair: count for pair, count in pairs.items() if only in pair}

    in_a_pair = {dog_id for pair in pairs for dog_id in pair}
    dogs = Dog.query.filter(Dog.dog_id.in_(in_a_pair)).order_by(Dog.dog_name)

    return jsonify({'dogs': [{'id': dog.dog_id, 'name': dog.dog_name,
                              'photo': url_for('static', filename='images/' + dog.photo),
                              'url': url_for('dog_page', dog_id=dog.dog_id)} for dog in dogs],
                    'friendships': [{'source': a, 'target': b, 'times': times}
                                    for (a, b), times in sorted(pairs.items(), key=lambda p: (-p[1], p[0]))]})


@app.route('/adddog', methods=['GET'])
@login_required
def add_dog_form():
    """Show the intake form"""

    return render_template("adddog.html", form={})


@app.route('/adddog', methods=['POST'])
@login_required
def add_dog():
    """Takes the intake form, and adds a new dog to the database"""

    def reject(message):
        flash(message, 'error')
        return render_template("adddog.html", form=request.form), 400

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

    new_dog = Dog(dog_name=dog_name, breed=breed, age=age, gender=gender,
                       kennel_id=new_kennel.kennel_id, altered=altered == 'true',
                       intake_date=intake_date, dog_pic=filename)
    db.session.add(new_dog)
    db.session.commit()

    flash("You've added " + dog_name + " to the barn!", 'message')
    return redirect(url_for('dog_page', dog_id=new_dog.dog_id))


if __name__ == '__main__':

    connect_to_db(app, os.environ.get('DATABASE_URL'))

    PORT = int(os.environ.get("PORT", 5000))

    DEBUG = "NO_DEBUG" not in os.environ

    app.run(host="0.0.0.0", port=PORT, debug=DEBUG)
