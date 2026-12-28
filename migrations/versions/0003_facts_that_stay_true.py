"""Store birth dates instead of ages, drop the repeated intake date, and stop a dog playing with itself"""

from datetime import timedelta

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    connection = op.get_bind()

    # an age was a guess made when the dog arrived, so the birth date is one too
    dogs = connection.execute(sa.text("SELECT dog_id, age, intake_date FROM dog")
                              .columns(age=sa.Float, intake_date=sa.DateTime)).all()
    op.add_column("dog", sa.Column("birth_date", sa.Date))
    dog = sa.table("dog", sa.column("dog_id"), sa.column("birth_date", sa.Date))
    for row in dogs:
        born = row.intake_date.date() - timedelta(days=round(row.age * 365.25))
        connection.execute(dog.update().where(dog.c.dog_id == row.dog_id).values(birth_date=born))

    # the first kennel stay already starts on the intake date
    with op.batch_alter_table("dog") as batch:
        batch.drop_constraint(op.f("ck_dog_age"), type_="check")
        batch.alter_column("birth_date", existing_type=sa.Date, nullable=False)
        batch.drop_column("age")
        batch.drop_column("intake_date")

    # repeating the pupdate's dog here lets the database compare it with the playmate
    with op.batch_alter_table("dog_pupdate") as batch:
        batch.create_unique_constraint("uq_dog_pupdate_pupdate_id_dog_id", ["pupdate_id", "dog_id"])

    playmates = connection.execute(sa.text(
        "SELECT m.pupdate_id, p.dog_id, m.playmate_id FROM dog_pupdate_playmate m "
        "JOIN dog_pupdate p ON p.pupdate_id = m.pupdate_id WHERE m.playmate_id <> p.dog_id")).mappings().all()
    op.drop_table("dog_pupdate_playmate")
    table = op.create_table(
        "dog_pupdate_playmate",
        sa.Column("pupdate_id", sa.Integer, primary_key=True),
        sa.Column("dog_id", sa.Integer, nullable=False),
        sa.Column("playmate_id", sa.Integer, sa.ForeignKey("dog.dog_id"), primary_key=True),
        sa.ForeignKeyConstraint(["pupdate_id", "dog_id"], ["dog_pupdate.pupdate_id", "dog_pupdate.dog_id"]),
        sa.CheckConstraint("playmate_id <> dog_id", name=op.f("ck_dog_pupdate_playmate_not_itself")))
    op.create_index("ix_dog_pupdate_playmate_playmate_id", "dog_pupdate_playmate", ["playmate_id"])
    if playmates:
        connection.execute(table.insert(), [dict(row) for row in playmates])


def downgrade():
    raise NotImplementedError("Restore a backup instead.")
