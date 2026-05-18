"""Rename pullups to pushups

Revision ID: rename_pullups_to_pushups
Revises: add_planning_tasks
Create Date: 2026-04-25 00:03:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'rename_pullups_to_pushups'
down_revision = 'add_planning_tasks'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE data_types SET name = 'pushups', description = 'Pushup repetitions per set' WHERE name = 'pullups'")


def downgrade() -> None:
    op.execute("UPDATE data_types SET name = 'pullups', description = 'Pullup repetitions per set' WHERE name = 'pushups'")
