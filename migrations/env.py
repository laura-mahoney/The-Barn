"""Runs migrations. seed.py passes in its connection; the alembic command uses DATABASE_URL."""

import os

import sqlalchemy as sa
from alembic import context

from model import database_uri, db


def run(connection):
    context.configure(connection=connection, target_metadata=db.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")

if connection is not None:
    run(connection)
else:
    engine = sa.create_engine(database_uri(os.environ.get("DATABASE_URL")))
    with engine.connect() as connection:
        # rebuilding a SQLite table drops it for a moment, which foreign keys would forbid
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            connection.commit()
            # keeps an upgrade that fails from being left half done
            connection.exec_driver_sql("BEGIN")
        run(connection)
        connection.commit()
