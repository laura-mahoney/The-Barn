"""Split pupdates into shift and dog levels, and replace repeated columns with linking tables

Works on a database from 2017 too, which has no dog photos and shorter columns. In those, the scores are only in
the commands table. Later ones also have them as a string of digits, like "4430444".
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

ACTIVITIES = [("dogmountain", "Dog mountain"), ("flirtpole", "Flirt pole"), ("drills", "Drills"),
              ("walkonleash", "Walk on leash"), ("pushups", "Push-ups"), ("fetch", "Fetch")]
COMMANDS = [("wait", "Wait"), ("sit", "Sit"), ("down", "Down"), ("drop", "Drop"),
            ("leaveit", "Leave it"), ("shake", "Shake"), ("stay", "Stay")]


def read_old_data(connection):
    names = ("barncrewshift", "dog", "shift", "dogshift", "activities", "commands", "dogshiftactivities",
             "dogshiftcommands", "dogplaymates")
    tables = sa.MetaData()
    tables.reflect(connection, only=names)
    return {name: connection.execute(sa.select(tables.tables[name]).order_by(*tables.tables[name].primary_key))
            .mappings().all() for name in names}


def read_hours(old):
    """{shift_id: hours} from durations like '3 hours'. The 2017 form's untouched menu sent 'Duration'."""

    hours = {}
    for shift in old["shift"]:
        number = (shift["duration"] or "").split(" ")[0]
        if number.isdigit() and int(number) > 0:
            hours[shift["shift_id"]] = int(number)
        elif shift["duration"] not in (None, "", "Duration"):
            raise ValueError("Shift %s has a length this migration can't read: %r. Nothing has been changed."
                             % (shift["shift_id"], shift["duration"]))
    return hours


def read_pupdates(old):
    """{(shift_id, dog_id): everything recorded}. A dog written up twice in one shift gets one, with both notes."""

    activities = {row["activity_id"]: row for row in old["activities"]}
    commands = {row["commands_id"]: row for row in old["commands"]}
    pupdates, by_dogshift = {}, {}

    def find(row):
        return pupdates.setdefault((row["shift_id"], row["dog_id"]),
                                   {"notes": [], "activities": set(), "scores": {}, "playmates": set()})

    for row in old["dogshift"]:
        pupdate = by_dogshift[row["dogshift_id"]] = find(row)
        if row["notes"] and row["notes"] not in pupdate["notes"]:
            pupdate["notes"].append(row["notes"])

    for row in old["dogshiftactivities"]:
        done = activities.get(row["activity_id"], {})
        by_dogshift[row["dogshift_id"]]["activities"].update(n for n, _ in ACTIVITIES if done.get(n) == "yes")

    for row in old["dogshiftcommands"]:
        digits = row["score"] or ""
        for place, (name, _) in enumerate(COMMANDS):
            score = commands[row["commands_id"]][name] or int(digits[place:place + 1] or 0)
            if 1 <= score <= 5:
                by_dogshift[row["dogshift_id"]]["scores"][name] = score

    for row in old["dogplaymates"]:
        find(row)["playmates"].update({row["play_mate1"], row["play_mate2"]} - {None, row["dog_id"]})

    for (shift_id, dog_id), pupdate in pupdates.items():
        pupdate["notes"] = "\n\n".join(pupdate["notes"])
        if len(pupdate["notes"]) > 3000:
            raise ValueError("Dog %s has more than 3000 characters of notes in shift %s. Nothing has been changed."
                             % (dog_id, shift_id))
    return pupdates


def upgrade():
    connection = op.get_bind()
    old = read_old_data(connection)
    hours = read_hours(old)
    pupdates = read_pupdates(old)

    for table in ("dogplaymates", "dogshiftcommands", "dogshiftactivities", "commands", "activities", "dogshift",
                  "barncrewshift"):
        op.drop_table(table)

    # people
    with op.batch_alter_table("barncrew") as barncrew:
        barncrew.alter_column("email", type_=sa.String(254), existing_nullable=False)
        barncrew.alter_column("password", type_=sa.String(200), existing_nullable=False)
        barncrew.alter_column("phone", existing_type=sa.String(20), nullable=True)

    # dogs, and where they live
    has_photos = "dog_pic" in {column["name"] for column in sa.inspect(connection).get_columns("dog")}
    if not has_photos:
        op.add_column("dog", sa.Column("dog_pic", sa.String(200)))
        op.execute("UPDATE dog SET dog_pic = 'static/images/' || replace(dog_name, ' ', '-') || '.jpg'")

    with op.batch_alter_table("dog") as dog:
        dog.drop_column("kennel_id")
        dog.alter_column("dog_name", existing_type=sa.String(20), nullable=False)
        dog.alter_column("dog_pic", existing_type=sa.String(200), nullable=False)
        dog.create_unique_constraint("uq_dog_dog_name", ["dog_name"])
        dog.create_check_constraint(op.f("ck_dog_gender"), "gender IN ('Female', 'Male')")
        dog.create_check_constraint(op.f("ck_dog_age"), "age BETWEEN 0 AND 40")

    stay = op.create_table(
        "kennel_stay",
        sa.Column("stay_id", sa.Integer, primary_key=True),
        sa.Column("dog_id", sa.Integer, sa.ForeignKey("dog.dog_id"), nullable=False),
        sa.Column("kennel_id", sa.Integer, sa.ForeignKey("kennel.kennel_id"), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date),
        sa.Column("end_reason", sa.String(10)),
        sa.CheckConstraint("end_date >= start_date", name=op.f("ck_kennel_stay_ends_after_start")),
        sa.CheckConstraint("end_reason IN ('moved', 'adopted')", name=op.f("ck_kennel_stay_end_reason")),
        sa.CheckConstraint("(end_date IS NULL) = (end_reason IS NULL)", name=op.f("ck_kennel_stay_end_has_reason")))
    op.create_index("ix_kennel_stay_dog_id", "kennel_stay", ["dog_id"])
    op.create_index("ix_kennel_stay_kennel_id", "kennel_stay", ["kennel_id"])
    op.create_index("uq_kennel_stay_current", "kennel_stay", ["dog_id"], unique=True,
                    postgresql_where=sa.text("end_date IS NULL"), sqlite_where=sa.text("end_date IS NULL"))

    # shifts, and who worked them
    with op.batch_alter_table("shift") as shift_table:
        shift_table.add_column(sa.Column("hours", sa.Integer))
        shift_table.drop_column("duration")
        shift_table.drop_column("notes")
        shift_table.create_check_constraint(op.f("ck_shift_hours"), "hours > 0")
    op.create_index("ix_shift_date_time", "shift", ["date_time"])

    shift_crew = op.create_table(
        "shift_crew",
        sa.Column("shift_id", sa.Integer, sa.ForeignKey("shift.shift_id"), primary_key=True),
        sa.Column("crew_id", sa.Integer, sa.ForeignKey("barncrew.crew_id"), primary_key=True),
        sa.Column("role", sa.String(10), nullable=False),
        sa.CheckConstraint("role IN ('lead', 'support')", name=op.f("ck_shift_crew_role")))
    op.create_index("ix_shift_crew_crew_id", "shift_crew", ["crew_id"])
    op.create_index("uq_shift_crew_lead", "shift_crew", ["shift_id"], unique=True,
                    postgresql_where=sa.text("role = 'lead'"), sqlite_where=sa.text("role = 'lead'"))

    # pupdates about the whole barn
    shift_pupdate = op.create_table(
        "shift_pupdate",
        sa.Column("shift_id", sa.Integer, sa.ForeignKey("shift.shift_id"), primary_key=True),
        sa.Column("notes", sa.String(3000), nullable=False))

    # pupdates about one dog
    activity = op.create_table("activity", sa.Column("activity_id", sa.Integer, primary_key=True),
                               sa.Column("label", sa.String(30), nullable=False, unique=True))
    command = op.create_table("command", sa.Column("command_id", sa.Integer, primary_key=True),
                              sa.Column("label", sa.String(30), nullable=False, unique=True))
    dog_pupdate = op.create_table(
        "dog_pupdate",
        sa.Column("pupdate_id", sa.Integer, primary_key=True),
        sa.Column("shift_id", sa.Integer, sa.ForeignKey("shift.shift_id"), nullable=False),
        sa.Column("dog_id", sa.Integer, sa.ForeignKey("dog.dog_id"), nullable=False),
        sa.Column("notes", sa.String(3000), nullable=False),
        sa.UniqueConstraint("shift_id", "dog_id"))
    op.create_index("ix_dog_pupdate_dog_id", "dog_pupdate", ["dog_id"])
    pupdate_activity = op.create_table(
        "dog_pupdate_activity",
        sa.Column("pupdate_id", sa.Integer, sa.ForeignKey("dog_pupdate.pupdate_id"), primary_key=True),
        sa.Column("activity_id", sa.Integer, sa.ForeignKey("activity.activity_id"), primary_key=True))
    op.create_index("ix_dog_pupdate_activity_activity_id", "dog_pupdate_activity", ["activity_id"])
    pupdate_playmate = op.create_table(
        "dog_pupdate_playmate",
        sa.Column("pupdate_id", sa.Integer, sa.ForeignKey("dog_pupdate.pupdate_id"), primary_key=True),
        sa.Column("playmate_id", sa.Integer, sa.ForeignKey("dog.dog_id"), primary_key=True))
    op.create_index("ix_dog_pupdate_playmate_playmate_id", "dog_pupdate_playmate", ["playmate_id"])
    command_score = op.create_table(
        "command_score",
        sa.Column("pupdate_id", sa.Integer, sa.ForeignKey("dog_pupdate.pupdate_id"), primary_key=True),
        sa.Column("command_id", sa.Integer, sa.ForeignKey("command.command_id"), primary_key=True),
        sa.Column("score", sa.Integer, nullable=False),
        sa.CheckConstraint("score BETWEEN 1 AND 5", name=op.f("ck_command_score_score")))
    op.create_index("ix_command_score_command_id", "command_score", ["command_id"])

    # move the data over
    def insert(table, rows):
        if rows:
            connection.execute(table.insert(), rows)

    # one at a time, so the ids follow the order of the lists
    for label in [label for _, label in ACTIVITIES]:
        connection.execute(activity.insert().values(label=label))
    for label in [label for _, label in COMMANDS]:
        connection.execute(command.insert().values(label=label))
    activity_ids = {row.label: row.activity_id for row in connection.execute(sa.select(activity))}
    command_ids = {row.label: row.command_id for row in connection.execute(sa.select(command))}

    insert(stay, [{"dog_id": dog["dog_id"], "kennel_id": dog["kennel_id"], "start_date": dog["intake_date"].date()}
                  for dog in old["dog"]])

    for shift_id, length in hours.items():
        connection.execute(sa.text("UPDATE shift SET hours = :hours WHERE shift_id = :id"),
                           {"hours": length, "id": shift_id})
    insert(shift_pupdate, [{"shift_id": shift["shift_id"], "notes": shift["notes"]}
                           for shift in old["shift"] if shift["notes"]])

    roles = {}
    for row in old["barncrewshift"]:
        people = roles.setdefault(row["shift_id"], {})
        people.setdefault(row["crew_id"], "support" if people else "lead")
        if row["support_id"]:
            people.setdefault(row["support_id"], "support")
    insert(shift_crew, [{"shift_id": shift_id, "crew_id": crew_id, "role": role}
                        for shift_id, people in roles.items() for crew_id, role in people.items()])

    insert(dog_pupdate, [{"shift_id": shift_id, "dog_id": dog_id, "notes": pupdate["notes"]}
                         for (shift_id, dog_id), pupdate in pupdates.items()])
    ids = {(row.shift_id, row.dog_id): row.pupdate_id for row in connection.execute(sa.select(dog_pupdate))}

    insert(pupdate_activity, [{"pupdate_id": ids[key], "activity_id": activity_ids[label]}
                              for key, pupdate in pupdates.items()
                              for name, label in ACTIVITIES if name in pupdate["activities"]])
    insert(pupdate_playmate, [{"pupdate_id": ids[key], "playmate_id": playmate}
                              for key, pupdate in pupdates.items() for playmate in sorted(pupdate["playmates"])])
    insert(command_score, [{"pupdate_id": ids[key], "command_id": command_ids[label], "score": pupdate["scores"][name]}
                           for key, pupdate in pupdates.items()
                           for name, label in COMMANDS if name in pupdate["scores"]])


def downgrade():
    raise NotImplementedError("The old tables can't hold everything the new ones do. Restore a backup instead.")
