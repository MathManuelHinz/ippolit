"""Add pullups data type

Revision ID: add_pullups_data_type
Revises: b035b491d1d6
Create Date: 2026-04-25 00:01:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'add_pullups_data_type'
down_revision = 'b035b491d1d6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO data_types (name, description, data_kind, unit) "
        "VALUES ('pullups', 'Pullup repetitions per set', 'ARRAY', 'reps')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM data_types WHERE name = 'pullups'")
