"""LMS 2.16.0 (new course from scratch): an assignment's own release time and whether it is individual or team work. Additive only.

Revision ID: 0031
Revises: 0030
"""
import sqlalchemy as sa
from alembic import op

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('opens_at', sa.DateTime(timezone=True)))
    op.add_column('tasks', sa.Column('work', sa.String(10), nullable=False, server_default='individual'))


def downgrade():
    op.drop_column('tasks', 'work')
    op.drop_column('tasks', 'opens_at')
