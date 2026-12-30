"""Record which dogs should be kept apart"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "dog_alert",
        sa.Column("alert_id", sa.Integer, primary_key=True),
        sa.Column("dog_a_id", sa.Integer, sa.ForeignKey("dog.dog_id"), nullable=False),
        sa.Column("dog_b_id", sa.Integer, sa.ForeignKey("dog.dog_id"), nullable=False),
        sa.Column("shift_id", sa.Integer, sa.ForeignKey("shift.shift_id"), nullable=False),
        sa.Column("what_happened", sa.String(500), nullable=False),
        sa.Column("cleared_on", sa.Date),
        sa.Column("cleared_by", sa.Integer, sa.ForeignKey("barncrew.crew_id")),
        sa.Column("cleared_reason", sa.String(500)),
        sa.CheckConstraint("dog_a_id < dog_b_id", name=op.f("ck_dog_alert_one_way_round")),
        sa.CheckConstraint("what_happened <> '' AND cleared_reason <> ''", name=op.f("ck_dog_alert_not_blank")),
        sa.CheckConstraint("(cleared_on IS NULL) = (cleared_by IS NULL) AND (cleared_on IS NULL) = (cleared_reason IS NULL)",
                           name=op.f("ck_dog_alert_cleared_completely")))
    for column in ("dog_a_id", "dog_b_id", "shift_id", "cleared_by"):
        op.create_index("ix_dog_alert_" + column, "dog_alert", [column])
    op.create_index("uq_dog_alert_active", "dog_alert", ["dog_a_id", "dog_b_id"], unique=True,
                    postgresql_where=sa.text("cleared_on IS NULL"), sqlite_where=sa.text("cleared_on IS NULL"))


def downgrade():
    raise NotImplementedError("Restore a backup instead.")
