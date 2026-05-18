"""Add daily planning and weekly planning task types

Revision ID: add_planning_tasks
Revises: add_pullups_data_type
Create Date: 2026-04-25 00:02:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'add_planning_tasks'
down_revision = 'add_pullups_data_type'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO data_types (name, description, data_kind, unit) "
        "VALUES ('daily planning', 'Daily planning session completed', 'BOOLEAN', '')"
    )
    op.execute(
        "INSERT INTO data_types (name, description, data_kind, unit) "
        "VALUES ('weekly planning', 'Weekly planning session completed (every Sunday)', 'BOOLEAN', '')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM data_types WHERE name IN ('daily planning', 'weekly planning')")
