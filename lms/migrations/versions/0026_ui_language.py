"""LMS 2.12.6 (Q-5): each person's interface language (users.ui_lang: en | bn; English for everyone until they choose).

Revision ID: 0026
Revises: 0025
"""
import sqlalchemy as sa
from alembic import op

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('ui_lang', sa.String(2), nullable=False, server_default='en'))


def downgrade():
    op.drop_column('users', 'ui_lang')
