# The Barn

A shift log for the volunteers of a dog shelter. Each shift, the crew records how
every dog is doing in a short "pupdate", and the next crew sees it when they sign in.

**[Try the live demo](https://the-barn-w17i.onrender.com)**. It can take up to a minute to wake up, and nothing you
change is saved.

![The landing page](docs/landing.jpg)

## What it does

- **The barn page:** made for a phone. It opens on the latest shift, and tapping a dog that still needs a pupdate
  opens its form. Dogs to keep apart are listed at the top, with a red warning sign.
- **Shift pupdates:** start a shift, name who helped, and tell the next crew how the barn is doing.
- **Past shifts:** look back at any shift, with its shift pupdate and every dog pupdate.
- **Dog pupdates:** for each dog, log activities, playmates and notes, and score seven commands from 1 to 5.
- **Dog pages:** every pupdate in order, average scores with their history, and who the dog plays with.
- **Friends:** a map of close friends, with a red line between dogs that should be kept apart. Choosing a dog shows
  everyone it has played with.
- **Alerts:** report two dogs that didn't get along, and every crew is warned until somebody clears it and says why.
- **Intake and adoption:** add a new dog with a photo, move it between kennels, and record its adoption.

![A dog's page, with its pupdates, skills and friends](docs/dog-page.jpg)

![The friends map: blue lines join close friends, and a dashed red line marks two dogs to keep apart](docs/friends.jpg)

## The data model

A pupdate exists at two levels. A **shift pupdate** is about the barn as a whole, and a **dog pupdate** is
about one dog on that shift.

```mermaid
erDiagram
    positions |o--o{ barncrew : "is held by"
    barncrew ||--o{ shift_crew : works
    shift ||--o{ shift_crew : "is worked by"
    shift ||--o| shift_pupdate : "has one about the barn"
    shift ||--o{ dog_pupdate : "has one per dog"
    dog ||--o{ dog_pupdate : "is written about in"
    dog ||--o{ kennel_stay : has
    kennel ||--o{ kennel_stay : houses
    dog_pupdate ||--o{ command_score : records
    command ||--o{ command_score : "is scored in"
    dog_pupdate ||--o{ dog_pupdate_activity : lists
    activity ||--o{ dog_pupdate_activity : "is done in"
    dog_pupdate ||--o{ dog_pupdate_playmate : lists
    dog ||--o{ dog_pupdate_playmate : "is a playmate in"

    dog ||--o{ dog_alert : "is one of two in"
    shift ||--o{ dog_alert : "is where it happened"
    barncrew |o--o{ dog_alert : clears

    positions { string pos_code PK }
    barncrew { int crew_id PK
        string fname
        string lname
        string email UK
        string phone
        string password
        string pos_code FK }
    shift { int shift_id PK
        datetime date_time
        int hours }
    shift_crew { int shift_id PK, FK
        int crew_id PK, FK
        string role "lead or support" }
    shift_pupdate { int shift_id PK, FK
        string notes }
    dog_pupdate { int pupdate_id PK
        int shift_id FK "unique with dog_id"
        int dog_id FK
        string notes }
    dog { int dog_id PK
        string dog_name UK
        string breed
        string gender
        bool altered
        date birth_date "often a guess"
        string dog_pic }
    kennel { int kennel_id PK
        string size
        bool dog_door
        bool indoor }
    kennel_stay { int stay_id PK
        int dog_id FK
        int kennel_id FK
        date start_date
        date end_date "empty while the dog lives there"
        string end_reason "moved or adopted" }
    activity { int activity_id PK
        string label UK }
    command { int command_id PK
        string label UK }
    command_score { int pupdate_id PK, FK
        int command_id PK, FK
        int score "1 to 5" }
    dog_pupdate_activity { int pupdate_id PK, FK
        int activity_id PK, FK }
    dog_pupdate_playmate { int pupdate_id PK, FK
        int dog_id FK "the pupdate's own dog"
        int playmate_id PK, FK }
    dog_alert { int alert_id PK
        int dog_a_id FK "always the lower id"
        int dog_b_id FK
        int shift_id FK
        string what_happened
        date cleared_on "empty while active"
        int cleared_by FK
        string cleared_reason }
```

The choices behind it:

- **Activities and commands are rows, not columns.** Teaching the dogs a new command takes one new row, and it
  shows up on the form.
- **An unpracticed command has no row,** so it can't pull down a dog's average.
- **Keys carry the rules.** `shift_pupdate` shares the shift's key, which limits a shift to one. `dog_pupdate`
  is unique on shift and dog, so a dog can't be written up twice.
- **Kennels are a history.** A partial unique index allows one open stay per dog. Adoption is how a stay ends,
  so a dog that comes back just starts a new one.
- **Facts that change are worked out.** A dog's age comes from its birth date, and its intake date is the start of
  its first kennel stay.
- **A dog can't be its own playmate.** `dog_pupdate_playmate` repeats the pupdate's dog so a check can compare the
  two, and a two-column foreign key stops the copy from ever disagreeing with the pupdate.
- **Capital letters don't make a new person or dog.** Emails are stored in lower case, and a unique index on
  `lower(dog_name)` treats Lolo and LOLO as one dog.
- **Friendships are derived, not stored.** They come from who each dog played with, so they can't drift out of date.
- **Alerts are stored, not derived.** Two dogs that never played together may just not have met, so a person reports an
  alert and a person clears it. The lower id always goes first, which makes Spot and Toby the same pair as Toby and
  Spot, and a partial unique index allows each pair one active alert. Cleared alerts stay as history.

The database enforces these itself, on PostgreSQL and SQLite, and `tests/test_database.py` checks that it does.

### Questions it can answer

Which dogs have improved the most?

```sql
WITH ranked AS (
    SELECT p.dog_id, s.command_id, s.score,
           row_number() OVER (PARTITION BY p.dog_id, s.command_id ORDER BY sh.date_time) AS first_place,
           row_number() OVER (PARTITION BY p.dog_id, s.command_id ORDER BY sh.date_time DESC) AS last_place
    FROM command_score s
    JOIN dog_pupdate p ON p.pupdate_id = s.pupdate_id
    JOIN shift sh ON sh.shift_id = p.shift_id
)
SELECT d.dog_name, c.label AS command, a.score AS first_score, z.score AS latest_score
FROM ranked a
JOIN ranked z ON z.dog_id = a.dog_id AND z.command_id = a.command_id AND z.last_place = 1
JOIN dog d ON d.dog_id = a.dog_id
JOIN command c ON c.command_id = a.command_id
WHERE a.first_place = 1 AND z.score > a.score
ORDER BY z.score - a.score DESC, d.dog_name, c.command_id
LIMIT 5;
```

Who are the best friends? Either dog's pupdate can mention the other, so each pair is put in the same order
and counted once per shift.

```sql
WITH pairs AS (
    SELECT DISTINCT p.shift_id,
           CASE WHEN p.dog_id < m.playmate_id THEN p.dog_id ELSE m.playmate_id END AS dog_a,
           CASE WHEN p.dog_id < m.playmate_id THEN m.playmate_id ELSE p.dog_id END AS dog_b
    FROM dog_pupdate p
    JOIN dog_pupdate_playmate m ON m.pupdate_id = p.pupdate_id
)
SELECT a.dog_name, b.dog_name AS friend, count(*) AS shifts_together
FROM pairs
JOIN dog a ON a.dog_id = pairs.dog_a
JOIN dog b ON b.dog_id = pairs.dog_b
GROUP BY a.dog_id, a.dog_name, b.dog_id, b.dog_name
ORDER BY shifts_together DESC, a.dog_name, b.dog_name
LIMIT 5;
```

Which dogs living at the barn did the latest shift not write about?

```sql
SELECT d.dog_name, stay.kennel_id
FROM (SELECT shift_id, date_time FROM shift ORDER BY date_time DESC LIMIT 1) latest
JOIN kennel_stay stay ON stay.start_date <= date(latest.date_time)
                     AND (stay.end_date IS NULL OR stay.end_date > date(latest.date_time))
JOIN dog d ON d.dog_id = stay.dog_id
LEFT JOIN dog_pupdate p ON p.shift_id = latest.shift_id AND p.dog_id = d.dog_id
WHERE p.pupdate_id IS NULL
ORDER BY d.dog_name;
```

## Built with

- Python and Flask, with Flask-SQLAlchemy and Alembic migrations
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

`seed.py` adds 15 dogs, a made-up crew, two made-up alerts and the pupdates written in 2017. It moves their dates so that the
newest shift was yesterday. If the database already has data, it only updates the tables. **Back up first**, then run it after pulling changes to the data model.

### Settings

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Database to use. Defaults to a local PostgreSQL database named `thebarn`. |
| `SECRET_KEY` | Signs login sessions. Without it, everyone is signed out when the server restarts. |
| `DEMO_MODE` | Set to any value for a public demo. Visitors get a "Try the demo" button, and nobody can sign in, register or change anything. |
| `PORT` | Port to listen on. Defaults to 5000. |
| `NO_DEBUG` | Set to any value to turn off debug mode. Always set it on a public server. |

## Put it online

`render.yaml` sets up the public demo on [Render](https://render.com)'s free plan:

1. Sign in to Render with GitHub, then choose **New > Blueprint**.
2. Connect this repo and pick the branch to deploy.
3. Check the list of what will be created, then choose **Deploy Blueprint**.

The free plan stops the site after 15 quiet minutes, and the next visit takes about a minute to wake it.

The demo runs on SQLite, because visitors can't save anything. To use the app for real, leave out `DEMO_MODE`,
point `DATABASE_URL` at a PostgreSQL database that is backed up, and put uploaded photos on a disk that lasts.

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
| `wsgi.py`, `render.yaml`, `Procfile` | Running it in production, with Gunicorn |
| `model.py` | Database tables |
| `migrations/` | Every change to the tables, including the move from the 2017 design |
| `seed.py`, `seed_data/` | Starting data. `thebarn-2017.sql` is a dump of the original 2017 database, kept for reference. |
| `templates/`, `static/` | Pages, styles, scripts and photos |
| `tests/` | Tests |

## History

I first built The Barn in 2017, on Python 2. In 2026 I brought it back to life: repaired the features
that no longer worked, added tests, moved it to current versions of Python and Flask, redesigned it, and rebuilt its data model.
