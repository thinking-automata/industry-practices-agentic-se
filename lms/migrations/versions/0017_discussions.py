"""LMS 2.11.6 (QW-5): safer discussions. Anonymous-to-classmates posts, teacher endorsement, "Same question" (+1) and Follow.
New post columns (existing posts stay named and unendorsed) and one table for +1 and follows.

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('posts', sa.Column('anonymous', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('posts', sa.Column('endorsed_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')))
    op.add_column('posts', sa.Column('endorsed_at', sa.DateTime(timezone=True)))
    op.create_table(
        'thread_marks',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('thread_id', sa.Integer(), sa.ForeignKey('threads.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(8), nullable=False),            # same | follow
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('thread_id', 'user_id', 'kind', name='uq_thread_mark_once'),
    )
    op.create_index('ix_thread_marks_thread', 'thread_marks', ['thread_id', 'kind'])


def downgrade():
    op.drop_index('ix_thread_marks_thread', 'thread_marks')
    op.drop_table('thread_marks')
    op.drop_column('posts', 'endorsed_at')
    op.drop_column('posts', 'endorsed_by')
    op.drop_column('posts', 'anonymous')
