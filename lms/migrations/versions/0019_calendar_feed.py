"""LMS 2.11.9 (QW-9): personal calendar feed. The secret URL is an HMAC of the user and this counter; resetting the link
raises the counter, so the old URL stops working. Nothing secret is stored.

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('calendar_version', sa.Integer(), nullable=False, server_default='0'))


def downgrade():
    op.drop_column('users', 'calendar_version')
