"""Routes for The Barn"""

import os
import secrets
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

import bcrypt
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from jinja2 import StrictUndefined
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter
from werkzeug.utils import secure_filename

from model import (Activity, Barncrew, Command, Dog, DogAlert, DogPupdate, Kennel, KennelStay, Shift, ShiftCrew,
                   ShiftPupdate, connect_to_db, db, dog_pupdate_playmate)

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

# For a public site: visitors look around as the first crew member, and nobody can change anything
app.config['DEMO_MODE'] = 'DEMO_MODE' in os.environ


# the biggest id a database column can hold
BIGGEST_ID = 2**31 - 1


class RowId(IntegerConverter):
    """An id in an address. One too big to exist is a page that isn't there."""

    def __init__(self, *args, **options):
        super().__init__(*args, **{'max': BIGGEST_ID, **options})


app.url_map.converters['int'] = RowId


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

            # in the demo, a link to any page works without clicking Try the demo first
            if app.config['DEMO_MODE']:
                g.crew = Barncrew.query.order_by(Barncrew.crew_id).first()
                if g.crew is None:
                    return redirect('/')
                session['crew_id'] = g.crew.crew_id
                return view(*args, **kwargs)

            flash("Please Sign In First", 'error')
            return redirect('/sign_in')

        return view(*args, **kwargs)

    return wrapped


@app.before_request
def refuse_null_characters():
    """No keyboard types them, and PostgreSQL can't store them"""

    if any('\0' in value for values in request.form.listvalues() for value in values):
        abort(400)


@app.before_request
def protect_demo():
    """In demo mode, turn away every request that could change something, whoever sends it"""

    if not app.config['DEMO_MODE'] or request.endpoint == 'demo_sign_in':
        return None

    # there are no accounts in the demo
    if request.endpoint in ('sign_in_form', 'sign_in_process', 'register_form', 'register_process'):
        return redirect('/')

    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return None

    if request.path.endswith('.json'):
        return jsonify({'demo': True, 'error': "This is a demo, so your pupdate wasn't saved."}), 403

    if request.endpoint == 'create_shift':
        latest = get_latest_shift()
        if latest:
            flash("The demo can't start a new shift, so here's a past one to try", 'message')
            return redirect(url_for('shift_notes', shift_id=latest.shift_id))

    flash("This is a demo, so nothing was saved", 'message')
    return redirect('/thebarn')


@app.after_request
def add_security_headers(response):
    """Tell browsers what this site never does, so nobody else can make it"""

    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net/npm/d3@7.9.0/; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'

    # hosts like Render handle https themselves, and say so in this header
    if request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https':
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'

    return response


@app.errorhandler(HTTPException)
def show_error(error):
    """An error page with a way back. Also used for crashes, which arrive here as a 500."""

    title, message = {
        404: ("Nothing here", "That page doesn't exist, or it has been removed."),
        413: ("That file is too big", "Photos can be up to 16 MB. Go back and choose a smaller one."),
        500: ("Something went wrong", "That's our fault, not yours. Go back and try again."),
    }.get(error.code, ("That didn't work", "Go back and try again."))

    if request.path.endswith('.json'):
        return jsonify({'error': message}), error.code

    return render_template("error.html", title=title, message=message), error.code


def to_int(value):
    """Turn a form value into an int, or None if it is missing, not a number, or too big for the database"""

    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if abs(number) <= BIGGEST_ID else None


def to_day(value):
    """Turn a form's date into a date. Raises ValueError if it's missing or looks like a typing mistake."""

    day = date.fromisoformat(value or "")

    # the server's clock can be a day behind the barn's
    if not 2000 <= day.year or day > date.today() + timedelta(days=1):
        raise ValueError("Not a likely date")
    return day


def shift_from_form():
    """When the shift was and how long it took, from the form. Raises ValueError if the date or time is wrong."""

    day = to_day(request.form.get("date"))
    start = datetime.strptime(request.form.get("time", ""), "%H:%M").time()
    hours = to_int(request.form.get("hours"))

    return {'date_time': datetime.combine(day, start), 'hours': hours if hours in range(1, 25) else None}


def get_by_id(model, value):
    """Find a row by an id that came from the browser, or None"""

    row_id = to_int(value)
    return db.session.get(model, row_id) if row_id is not None else None


def ids_from_form(name):
    """Every id ticked under one name in a form"""

    return {number for number in map(to_int, request.form.getlist(name)) if number is not None}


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
def format_age(birth_date):
    """How old a dog born on a date is today"""

    today = date.today()
    months = (today.year - birth_date.year) * 12 + today.month - birth_date.month - (today.day < birth_date.day)
    if months < 12:
        months = max(1, months)
        return f"{months} month{'s' if months != 1 else ''}"
    return f"{months // 12} year{'s' if months >= 24 else ''}"


@app.template_filter('names')
def format_names(names):
    names = [name.replace(" ", "\N{NO-BREAK SPACE}") for name in names]    # keeps an initial beside its name
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


@app.template_filter('hours')
def format_hours(hours):
    return f"{hours} hour{'s' if hours != 1 else ''}"


def get_pupdates(**which):
    """Dog pupdates for one shift_id or dog_id, newest shift first, then by dog"""

    return (DogPupdate.query.filter_by(**which).join(DogPupdate.shift).join(DogPupdate.dog)
            .order_by(Shift.date_time.desc(), Dog.dog_name)
            .options(selectinload(DogPupdate.shift).selectinload(Shift.crew).selectinload(ShiftCrew.member),
                     selectinload(DogPupdate.dog), selectinload(DogPupdate.activities),
                     selectinload(DogPupdate.playmates),
                     selectinload(DogPupdate.scores)).all())


def get_latest_shift():
    return Shift.query.order_by(Shift.date_time.desc(), Shift.shift_id.desc()).first()


def get_shift_dogs(shift):
    """The dogs to write about on a shift, and {dog_id: pupdate} for the ones that are done"""

    saved = {pupdate.dog_id: pupdate for pupdate in get_pupdates(shift_id=shift.shift_id)}

    # the dogs who lived here that day, and any others already written about
    mentioned = saved.keys() | {friend.dog_id for pupdate in saved.values() for friend in pupdate.playmates}
    dogs = Dog.query.filter(Dog.at_barn_on(shift.date_time.date()) | Dog.dog_id.in_(mentioned))

    return dogs.order_by(Dog.dog_name).all(), saved


def get_latest_notes():
    """{dog_id: the last thing anybody wrote about the dog}"""

    newest_first = func.row_number().over(partition_by=DogPupdate.dog_id, order_by=Shift.date_time.desc())
    notes = (select(DogPupdate.dog_id, DogPupdate.notes, newest_first.label("place"))
             .join(DogPupdate.shift).where(DogPupdate.notes != "").subquery())

    return dict(db.session.execute(select(notes.c.dog_id, notes.c.notes).where(notes.c.place == 1)).all())


def get_friendships(dog_id=None):
    """How many shifts each pair of dogs played together in, closest friends first"""

    a, b = DogPupdate.dog_id, dog_pupdate_playmate.c.playmate_id

    # both dogs' pupdates can mention the same friendship, so put each pair in order and count it once per shift
    pairs = (select(DogPupdate.shift_id, case((a < b, a), else_=b).label("dog"), case((a < b, b), else_=a).label("friend"))
             .join(dog_pupdate_playmate, dog_pupdate_playmate.c.pupdate_id == DogPupdate.pupdate_id)
             .distinct().subquery())
    times = func.count().label("times")
    query = (select(pairs.c.dog, pairs.c.friend, times).group_by(pairs.c.dog, pairs.c.friend)
             .order_by(times.desc(), pairs.c.dog, pairs.c.friend))
    if dog_id is not None:
        query = query.where((pairs.c.dog == dog_id) | (pairs.c.friend == dog_id))

    return db.session.execute(query).all()


def get_alerts(*conditions):
    """Alerts about dogs that don't get along, newest first"""

    return (DogAlert.query.join(DogAlert.shift).filter(*conditions)
            .order_by(Shift.date_time.desc(), DogAlert.alert_id.desc())
            .options(selectinload(DogAlert.dog_a), selectinload(DogAlert.dog_b), selectinload(DogAlert.shift),
                     selectinload(DogAlert.clearer)).all())


def get_active_alerts():
    return get_alerts(DogAlert.cleared_on.is_(None))


def about_dog(dog_id):
    """Condition for alerts with a dog on either side"""

    return (DogAlert.dog_a_id == dog_id) | (DogAlert.dog_b_id == dog_id)


def get_skills(dog):
    """For each command: the average score, and the points of a line showing every score over time"""

    skills = []
    pupdates = get_pupdates(dog_id=dog.dog_id)[::-1]
    for command in Command.query.order_by(Command.command_id):
        scores = [row.score for pupdate in pupdates for row in pupdate.scores if row.command_id == command.command_id]
        if scores:
            step = 100 / max(1, len(scores) - 1)
            skills.append({'label': command.label,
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

    crew = Barncrew.query.order_by(Barncrew.crew_id).first() if app.config['DEMO_MODE'] else None
    if crew is None:
        flash("The demo isn't available right now", 'error')
        return redirect('/')

    session['crew_id'] = crew.crew_id
    return redirect('/thebarn')


@app.route('/register', methods=["GET"])
def register_form():
    """ Show form for user signup."""

    return render_template("register_form.html")


@app.route('/register', methods=['POST'])
def register_process():
    """Process registration"""

    email = request.form.get("email", "").strip().lower()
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

    email = request.form.get("email", "").strip().lower()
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
    """The dashboard: the latest shift, who still needs a pupdate on it, and all of the dogs"""

    shift = get_latest_shift()
    shift_dogs, saved = get_shift_dogs(shift) if shift else ([], {})

    page = render_template("barn.html",
                           crew=g.crew,
                           dogs=Dog.query.order_by(Dog.dog_name).options(selectinload(Dog.stays)).all(),
                           latest_notes=get_latest_notes(),
                           all_crew=Barncrew.query.order_by(Barncrew.fname, Barncrew.lname).all(),
                           # dogs that have been adopted can't meet here
                           alerts=[alert for alert in get_active_alerts() if alert.dog_a.kennel and alert.dog_b.kennel],
                           shift=shift,
                           shift_dogs=shift_dogs,
                           waiting=[dog for dog in shift_dogs if dog.dog_id not in saved],
                           written_shift=Shift.query.join(Shift.pupdate).order_by(Shift.date_time.desc()).first())

    # going back here after saving a pupdate must not show the old list of dogs
    return page, {'Cache-Control': 'no-store'}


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
        details = shift_from_form()
    except ValueError:
        flash("Please Choose a Time and a Date That Isn't in the Future", 'error')
        return redirect("/thebarn")

    support = Barncrew.query.filter(Barncrew.crew_id.in_(ids_from_form("support") - {g.crew.crew_id}))

    new_shift = Shift(**details, crew=[ShiftCrew(crew_id=g.crew.crew_id, role="lead")]
                      + [ShiftCrew(crew_id=member.crew_id, role="support") for member in support])
    db.session.add(new_shift)
    db.session.commit()

    # redirecting means that refreshing the notes page doesn't create another shift
    return redirect(url_for('shift_notes', shift_id=new_shift.shift_id))


@app.route('/addnotes/<int:shift_id>')
@login_required
def shift_notes(shift_id):
    """Page for adding pupdates and general notes to a shift"""

    shift = db.get_or_404(Shift, shift_id)

    dogs, saved = get_shift_dogs(shift)

    return render_template("addnotes.html", shift=shift, saved=saved, dogs=dogs, alerts=get_active_alerts(),
                           activities=Activity.query.order_by(Activity.activity_id).all(),
                           commands=Command.query.order_by(Command.command_id).all())


@app.route('/shifts')
@login_required
def shifts_page():
    """Every shift, newest first"""

    shifts = (Shift.query.order_by(Shift.date_time.desc(), Shift.shift_id.desc())
              .options(selectinload(Shift.pupdate), selectinload(Shift.crew).selectinload(ShiftCrew.member)))
    dog_counts = db.session.execute(select(DogPupdate.shift_id, func.count()).group_by(DogPupdate.shift_id))

    return render_template("shifts.html", shifts=shifts.all(), dog_counts=dict(dog_counts.all()))


@app.route('/shifts/<int:shift_id>')
@login_required
def shift_page(shift_id):
    """Everything written down during one shift"""

    shift = db.get_or_404(Shift, shift_id)

    return render_template("shift.html", shift=shift, pupdates=get_pupdates(shift_id=shift_id),
                           alerts=get_alerts(DogAlert.shift_id == shift_id))


@app.route('/shifts/<int:shift_id>', methods=['POST'])
@login_required
def change_shift(shift_id):
    """Correct when a shift was, or delete one that was started by mistake"""

    shift = db.get_or_404(Shift, shift_id)

    if request.form.get("action") == "delete":
        # other people's notes shouldn't disappear with it
        if shift.pupdate or shift.dog_pupdates:
            flash("A Shift With Pupdates Can't Be Deleted", 'error')
            return redirect(url_for('shift_page', shift_id=shift_id))

        db.session.delete(shift)
        db.session.commit()
        flash("Shift Deleted", 'message')
        return redirect("/shifts")

    try:
        details = shift_from_form()
    except ValueError:
        flash("Please Choose a Time and a Date That Isn't in the Future", 'error')
        return redirect(url_for('shift_page', shift_id=shift_id))

    shift.date_time, shift.hours = details['date_time'], details['hours']
    db.session.commit()

    flash("Shift Changed", 'message')
    return redirect(url_for('shift_page', shift_id=shift_id))


@app.route("/dog/notes.json", methods=['POST'])
@login_required
def dog_form():
    """Save one dog's pupdate for a shift, replacing what was there"""

    dog = get_by_id(Dog, request.form.get("dog-id"))
    shift = get_by_id(Shift, request.form.get("shift-id"))

    if dog is None or shift is None:
        return jsonify({'error': 'That dog or shift no longer exists'}), 400

    notes = request.form.get("pupdatenotes", "").strip()
    if len(notes) > 3000:
        return jsonify({'error': 'Notes can be up to 3000 characters'}), 400

    # a command that wasn't practiced has no score
    scores = {command.command_id: to_int(request.form.get("score-%s" % command.command_id))
              for command in Command.query}
    scores = {command_id: score for command_id, score in scores.items() if score in range(1, 6)}

    # dogs it didn't get along with
    clashed = Dog.query.filter(Dog.dog_id.in_(ids_from_form("clash") - {dog.dog_id})).order_by(Dog.dog_name).all()
    what_happened = request.form.get("what-happened", "").strip()
    if clashed and not what_happened:
        return jsonify({'error': 'Write what happened between %s and %s, so the next crew knows'
                                 % (dog.dog_name, format_names([other.dog_name for other in clashed]))}), 400
    if what_happened and not clashed:
        return jsonify({'error': "Choose which dog %s didn't get along with" % dog.dog_name}), 400
    if len(what_happened) > 500:
        return jsonify({'error': 'What happened can be up to 500 characters'}), 400

    already_apart = {alert.other(dog.dog_id) for alert in get_active_alerts() if dog in (alert.dog_a, alert.dog_b)}
    for other in clashed:
        if other in already_apart:
            return jsonify({'error': "There's already an alert for %s and %s. Write this in the notes instead."
                                     % (dog.dog_name, other.dog_name)}), 409

    # the form says which pupdate it is changing, so two people can't replace each other's by accident
    pupdate = DogPupdate.query.filter_by(shift_id=shift.shift_id, dog_id=dog.dog_id).first()
    already_written = (jsonify({'error': "Somebody else just wrote %s's pupdate. Copy your notes, then reload the page."
                                         % dog.dog_name}), 409)
    if pupdate and pupdate.pupdate_id != to_int(request.form.get("pupdate-id")):
        return already_written

    if pupdate is None:
        pupdate = DogPupdate(shift_id=shift.shift_id, dog_id=dog.dog_id)

    pupdate.record(notes=notes, activity_ids=ids_from_form("activity"), scores=scores,
                   playmate_ids=ids_from_form("playmate"))
    db.session.add(pupdate)
    for other in clashed:
        first, second = sorted((dog.dog_id, other.dog_id))
        db.session.add(DogAlert(dog_a_id=first, dog_b_id=second, shift_id=shift.shift_id, what_happened=what_happened))

    try:
        db.session.commit()
    except IntegrityError:
        # they saved in the moment since we looked
        db.session.rollback()
        return already_written

    return jsonify({"message": "Pupdate saved for " + dog.dog_name, "pupdate": pupdate.pupdate_id,
                    "alerts": [{"dog": other.dog_id, "name": other.dog_name} for other in clashed]})


@app.route('/submitnotes', methods=['POST'])
@login_required
def post_notes():
    """Save the shift's own pupdate, about the barn as a whole"""

    shift = get_by_id(Shift, request.form.get('shift-id'))

    if shift is None:
        flash("That Shift No Longer Exists", 'error')
        return redirect("/thebarn")

    notes = request.form.get('notes', '').strip()
    if len(notes) > 3000:
        flash("Notes Can Be Up To 3000 Characters", 'error')
        return redirect(url_for('shift_notes', shift_id=shift.shift_id))

    # writing nothing takes the pupdate away
    if not notes:
        shift.pupdate = None
    elif shift.pupdate:
        shift.pupdate.notes = notes
    else:
        shift.pupdate = ShiftPupdate(notes=notes)
    db.session.commit()

    flash("Shift Pupdate Saved!" if notes else "Shift Finished", 'message')
    return redirect("/thebarn")


@app.route('/dogs/<int:dog_id>')
@login_required
def dog_page(dog_id):
    """A dog's profile: skills, friends and every pupdate"""

    dog = db.get_or_404(Dog, dog_id)

    return render_template("dog.html", dog=dog, pupdates=get_pupdates(dog_id=dog_id), skills=get_skills(dog),
                           alerts=get_alerts(about_dog(dog_id)),
                           kennels=Kennel.query.order_by(Kennel.kennel_id).all(), today=date.today())


@app.route('/dogs/<int:dog_id>/home', methods=['POST'])
@login_required
def change_home(dog_id):
    """Move a dog to another kennel, record its adoption, or bring it back"""

    dog = db.get_or_404(Dog, dog_id)
    kennel = get_by_id(Kennel, request.form.get("kennel"))
    adopted = request.form.get("kennel") == "adopted"
    latest = dog.stays[0] if dog.stays else None

    def reject(message):
        flash(message, 'error')
        return redirect(url_for('dog_page', dog_id=dog_id))

    try:
        day = to_day(request.form.get("date"))
    except ValueError:
        return reject("Please Choose a Date That Isn't in the Future")

    if not adopted and kennel is None:
        return reject("Please Choose a Kennel")
    if adopted and dog.kennel is None:
        return reject(dog.dog_name + " Doesn't Live at the Barn Now")
    if kennel and kennel == dog.kennel:
        return reject(dog.dog_name + " Already Lives in That Kennel")
    if latest and day < (latest.end_date or latest.start_date):
        return reject("That Date is Before the Last Time %s Moved" % dog.dog_name)

    if latest and latest.end_date is None:
        latest.end_date = day
        latest.end_reason = "adopted" if adopted else "moved"
        # the old stay has to end before a new one can start
        db.session.flush()
    if kennel:
        db.session.add(KennelStay(dog_id=dog_id, kennel_id=kennel.kennel_id, start_date=day))
    db.session.commit()

    flash("%s Was Adopted!" % dog.dog_name if adopted else "%s Moved to Kennel %s" % (dog.dog_name, kennel.kennel_id),
          'message')
    return redirect(url_for('dog_page', dog_id=dog_id))


@app.route('/dogs/<int:dog_id>/alerts/<int:alert_id>', methods=['POST'])
@login_required
def clear_alert(dog_id, alert_id):
    """Let two dogs play together again. The alert is kept, with who cleared it and why."""

    alert = db.first_or_404(select(DogAlert).where(DogAlert.alert_id == alert_id, about_dog(dog_id)))
    reason = request.form.get("reason", "").strip()
    names = format_names([alert.dog_a.dog_name, alert.dog_b.dog_name])

    if not 0 < len(reason) <= 500:
        flash("Please Write Why It's Safe Now, in Up To 500 Characters", 'error')
    elif alert.cleared_on:
        flash("Somebody Already Cleared That Alert", 'message')
    else:
        alert.cleared_on, alert.cleared_by, alert.cleared_reason = date.today(), g.crew.crew_id, reason
        db.session.commit()
        flash("%s Can Play Together Again" % names, 'message')

    return redirect(url_for('dog_page', dog_id=dog_id))


@app.route('/friends')
@login_required
def friends_page():
    """The whole barn's friendships"""

    return render_template("friends.html", alerts=get_active_alerts())


@app.route('/friends.json')
@login_required
def friends_data():
    """Dogs, how many shifts each pair has played in, and who to keep apart. ?dog=1 keeps only that dog's."""

    only = to_int(request.args.get('dog'))

    pairs = get_friendships(only)
    alerts = [alert for alert in get_active_alerts() if only in (None, alert.dog_a_id, alert.dog_b_id)]
    dogs = (Dog.query.filter(Dog.dog_id.in_({dog_id for pair in pairs for dog_id in (pair.dog, pair.friend)}
                                            | {dog_id for alert in alerts for dog_id in (alert.dog_a_id, alert.dog_b_id)}))
            .order_by(Dog.dog_name))

    return jsonify({'dogs': [{'id': dog.dog_id, 'name': dog.dog_name,
                              'photo': url_for('static', filename='images/' + dog.photo),
                              'url': url_for('dog_page', dog_id=dog.dog_id)} for dog in dogs],
                    'friendships': [{'source': pair.dog, 'target': pair.friend, 'times': pair.times} for pair in pairs],
                    'alerts': [{'source': alert.dog_a_id, 'target': alert.dog_b_id, 'what': alert.what_happened,
                                'day': format_day(alert.shift.date_time)} for alert in alerts]})


@app.route('/adddog', methods=['GET'])
@login_required
def add_dog_form():
    """Show the intake form"""

    return render_template("adddog.html", form={}, kennels=Kennel.query.order_by(Kennel.kennel_id).all())


@app.route('/adddog', methods=['POST'])
@login_required
def add_dog():
    """Takes the intake form, and adds a new dog to the database"""

    def reject(message):
        flash(message, 'error')
        return render_template("adddog.html", form=request.form,
                               kennels=Kennel.query.order_by(Kennel.kennel_id).all()), 400

    dog_name = request.form.get('dog_name', '').strip()
    breed = request.form.get('breed', '').strip()
    gender = request.form.get('gender')
    altered = request.form.get('altered')
    kennel = get_by_id(Kennel, request.form.get('kennel'))

    if not dog_name or not breed or not kennel or gender not in ('Female', 'Male') or altered not in ('true', 'false'):
        return reject('Please Complete Missing Information')

    if len(dog_name) > 20 or len(breed) > 60:
        return reject('That Name or Breed is Too Long')

    try:
        age = float(request.form.get('age', ''))
    except ValueError:
        return reject('Please Complete Missing Information')

    try:
        intake_date = to_day(request.form.get('intake_date'))
    except ValueError:
        return reject("Please Choose an Intake Date That Isn't in the Future")

    if not 0 <= age <= 40:
        return reject('Please Enter an Age Between 0 and 40')

    if Dog.query.filter(func.lower(Dog.dog_name) == dog_name.lower()).first() is not None:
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

    new_dog = Dog(dog_name=dog_name, breed=breed, gender=gender, altered=altered == 'true', dog_pic=filename,
                  birth_date=intake_date - timedelta(days=round(age * 365.25)),
                  stays=[KennelStay(kennel_id=kennel.kennel_id, start_date=intake_date)])
    db.session.add(new_dog)
    db.session.commit()

    flash("You've added " + dog_name + " to the barn!", 'message')
    return redirect(url_for('dog_page', dog_id=new_dog.dog_id))


if __name__ == '__main__':

    connect_to_db(app, os.environ.get('DATABASE_URL'))

    PORT = int(os.environ.get("PORT", 5000))

    # debug mode lets visitors run code on the server, so a public demo never uses it
    DEBUG = "NO_DEBUG" not in os.environ and not app.config['DEMO_MODE']

    app.run(host="0.0.0.0", port=PORT, debug=DEBUG)
