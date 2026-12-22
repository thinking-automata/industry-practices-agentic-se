"""LMS 2.11.2: assistant answer votes and page feedback ("Was this page helpful?"). New tables.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'answer_votes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('message_id', sa.Integer(), sa.ForeignKey('ai_messages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('vote', sa.SmallInteger(), nullable=False),
        sa.Column('reason', sa.String(20)),
        sa.Column('comment', sa.String(1000)),
        sa.Column('qhash', sa.String(32)),
        sa.Column('source', sa.String(12)),
        sa.Column('model', sa.String(200)),
        sa.Column('role', sa.String(24)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.UniqueConstraint('message_id', 'user_id', name='uq_answer_vote_once'),
    )
    op.create_table(
        'page_feedback',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('role', sa.String(24)),
        sa.Column('path', sa.String(200)),
        sa.Column('helpful', sa.Boolean(), nullable=False),
        sa.Column('comment', sa.String(1000)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_page_feedback_created', 'page_feedback', ['created_at'])


def downgrade():
    op.drop_index('ix_page_feedback_created', 'page_feedback')
    op.drop_table('page_feedback')
    op.drop_table('answer_votes')
