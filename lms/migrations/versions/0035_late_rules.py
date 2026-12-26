"""LMS 2.19.0: late-penalty rules (per day, up to N days) and a per-student waiver with its reason. Additive.

Revision ID: 0035
Revises: 0034
"""
import sqlalchemy as sa
from alembic import op

revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('late_max_days', sa.Integer()))
    op.add_column('submissions', sa.Column('late_waiver', sa.Text()))


def downgrade():
    op.drop_column('submissions', 'late_waiver')
    op.drop_column('tasks', 'late_max_days')
