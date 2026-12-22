"""LMS 2.11.8 (QW-8): the assignment rubric is shown to students unless hidden; each teacher's private comment bank.

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('rubric_hidden', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        'bank_comments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('text', sa.String(2000), nullable=False),
        sa.Column('used', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_bank_comments_user', 'bank_comments', ['user_id'])


def downgrade():
    op.drop_index('ix_bank_comments_user', 'bank_comments')
    op.drop_table('bank_comments')
    op.drop_column('tasks', 'rubric_hidden')
