# The Barn

A shift log for the volunteers of a dog shelter. Each shift, the crew records how
every dog is doing in a short "pupdate", and the next crew sees it when they sign in.

![The landing page](docs/landing.jpg)

## What it does

- **Shift notes:** start a shift, name who helped, and leave general notes for the next crew.
- **Pupdates:** for each dog, log activities, playmates and notes, and score seven commands from 1 to 5.
- **Dog pages:** every pupdate in order, average scores with their history, and who the dog plays with.
- **Friends:** a map of which dogs play together, with thicker lines for closer friends.
- **Intake:** add a new dog with a photo.

![A dog's page, with its pupdates, skills and friends](docs/dog-page.jpg)

## Built with

- Python and Flask, with Flask-SQLAlchemy
- PostgreSQL, or SQLite for running it locally
- Hand-written CSS and plain JavaScript, with D3 for the friendship map
- pytest

## Run it locally

You need Python 3.13. These steps use SQLite, so there is no database to set up.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=sqlite:///barn.db
python seed.py
PORT=5001 python server.py
```

Then open http://localhost:5001 and register an account.

`seed.py` adds 15 dogs, a made-up crew and the pupdates written in 2017. It does nothing if the
database already has data.

### Settings

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Database to use. Defaults to a local PostgreSQL database named `thebarn`. |
| `SECRET_KEY` | Signs login sessions. Without it, everyone is signed out when the server restarts. |
| `DEMO_LOGIN` | Set to any value to add a "Try the demo" button, which signs visitors in as the first crew member. They can add and change data. |
| `PORT` | Port to listen on. Defaults to 5000. |
| `NO_DEBUG` | Set to any value to turn off debug mode. Always set it on a public server. |

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

Tests use a temporary SQLite database. To run them on PostgreSQL, set `TEST_DATABASE_URL` to an
empty database, because the tests **erase everything in it**.

## Where things are

| Path | What's in it |
|---|---|
| `server.py` | Routes |
| `model.py` | Database tables |
| `seed.py`, `seed_data/` | Starting data. `thebarn-2017.sql` is a dump of the original 2017 database, kept for reference. |
| `templates/`, `static/` | Pages, styles, scripts and photos |
| `tests/` | Tests |

## History

I first built The Barn in 2017, on Python 2. In 2026 I brought it back to life: repaired the features
that no longer worked, added tests, moved it to current versions of Python and Flask, and redesigned it.
