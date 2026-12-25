"""LMS 2.12.17 (re-audit M-1): a hard limit on wrong second-step codes. Additive only.

Revision ID: 0030
Revises: 0029
"""
import sqlalchemy as sa
from alembic import op

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('mfa_failures', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column('mfa_locked_until', sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column('users', 'mfa_locked_until')
    op.drop_column('users', 'mfa_failures')
