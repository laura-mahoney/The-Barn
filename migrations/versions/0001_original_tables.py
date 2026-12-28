"""The tables as first designed in 2017"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    def key(name):
        return sa.Column(name, sa.Integer, primary_key=True)

    def link(name, target, nullable=False):
        return sa.Column(name, sa.Integer, sa.ForeignKey(target), nullable=nullable)

    op.create_table("positions", sa.Column("pos_code", sa.String(10), primary_key=True))
    op.create_table("barncrew", key("crew_id"),
                    sa.Column("fname", sa.String(20), nullable=False),
                    sa.Column("lname", sa.String(20), nullable=False),
                    sa.Column("email", sa.String(254), nullable=False, unique=True),
                    sa.Column("phone", sa.String(20)),
                    sa.Column("password", sa.String(200), nullable=False),
                    sa.Column("pos_code", sa.String(10), sa.ForeignKey("positions.pos_code")))
    op.create_table("kennel", key("kennel_id"),
                    sa.Column("dog_door", sa.Boolean, nullable=False),
                    sa.Column("size", sa.String(10), nullable=False),
                    sa.Column("indoor", sa.Boolean, nullable=False))
    op.create_table("dog", key("dog_id"),
                    sa.Column("dog_name", sa.String(20)),
                    link("kennel_id", "kennel.kennel_id"),
                    sa.Column("breed", sa.String(60), nullable=False),
                    sa.Column("gender", sa.String(10), nullable=False),
                    sa.Column("altered", sa.Boolean, nullable=False),
                    sa.Column("age", sa.Float, nullable=False),
                    sa.Column("intake_date", sa.DateTime, nullable=False),
                    sa.Column("dog_pic", sa.String(200), nullable=False))
    op.create_table("shift", key("shift_id"),
                    sa.Column("date_time", sa.DateTime, nullable=False),
                    sa.Column("duration", sa.String(20)),
                    sa.Column("notes", sa.String(3000)))
    op.create_table("barncrewshift", key("bc_id"),
                    link("shift_id", "shift.shift_id"),
                    link("crew_id", "barncrew.crew_id"),
                    link("support_id", "barncrew.crew_id", nullable=True))
    op.create_table("dogshift", key("dogshift_id"),
                    link("shift_id", "shift.shift_id"),
                    link("dog_id", "dog.dog_id"),
                    sa.Column("notes", sa.String(3000), nullable=False))
    op.create_table("activities", key("activity_id"),
                    *[sa.Column(name, sa.String(20)) for name in
                      ("dogmountain", "flirtpole", "drills", "walkonleash", "pushups", "fetch")])
    op.create_table("commands", key("commands_id"),
                    *[sa.Column(name, sa.Integer) for name in
                      ("wait", "sit", "down", "drop", "leaveit", "shake", "stay")])
    op.create_table("dogshiftactivities", key("dsactivities_id"),
                    link("activity_id", "activities.activity_id", nullable=True),
                    link("dogshift_id", "dogshift.dogshift_id"))
    op.create_table("dogshiftcommands", key("dscommands_id"),
                    link("commands_id", "commands.commands_id"),
                    link("dogshift_id", "dogshift.dogshift_id"),
                    sa.Column("score", sa.String(10)))
    op.create_table("dogplaymates", key("id"),
                    link("shift_id", "shift.shift_id"),
                    link("dog_id", "dog.dog_id"),
                    link("play_mate1", "dog.dog_id", nullable=True),
                    link("play_mate2", "dog.dog_id", nullable=True))


def downgrade():
    for table in ("dogplaymates", "dogshiftcommands", "dogshiftactivities", "commands", "activities", "dogshift",
                  "barncrewshift", "shift", "dog", "kennel", "barncrew", "positions"):
        op.drop_table(table)
