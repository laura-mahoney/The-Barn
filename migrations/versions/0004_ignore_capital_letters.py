"""Treat emails and dog names as the same whatever their capital letters"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    connection = op.get_bind()

    # which account or dog to keep is a decision for a person
    for table, column in (("barncrew", "email"), ("dog", "dog_name")):
        seen = {}
        for value in connection.scalars(sa.text(f"SELECT {column} FROM {table}")).all():
            if value.lower() in seen:
                raise ValueError("%r and %r in %s only differ in capital letters. Nothing has been changed. Change one, "
                                 "then run this again." % (seen[value.lower()], value, table))
            seen[value.lower()] = value

    crew = sa.table("barncrew", sa.column("crew_id"), sa.column("email"))
    for crew_id, email in connection.execute(sa.select(crew.c.crew_id, crew.c.email)).all():
        connection.execute(crew.update().where(crew.c.crew_id == crew_id).values(email=email.lower()))

    with op.batch_alter_table("barncrew") as batch:
        batch.create_check_constraint(op.f("ck_barncrew_email_lowercase"), "email = lower(email)")

    # names keep their capitals, so their rule needs an index on the lower case version
    with op.batch_alter_table("dog") as batch:
        batch.drop_constraint("uq_dog_dog_name", type_="unique")
    op.create_index("uq_dog_dog_name_any_case", "dog", [sa.text("lower(dog_name)")], unique=True)


def downgrade():
    raise NotImplementedError("Restore a backup instead.")
