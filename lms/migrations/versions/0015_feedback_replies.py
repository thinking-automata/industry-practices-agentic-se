"""LMS 2.11: replies on feedback (QW-2): one thread per feedback item, private to the student and the course staff. New table.

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'feedback_replies',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('course_id', sa.Integer(), sa.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False),
        sa.Column('item', sa.String(12), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('author_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('seen_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_feedback_replies_item', 'feedback_replies', ['item', 'item_id'])
    op.create_index('ix_feedback_replies_course', 'feedback_replies', ['course_id', 'created_at'])


def downgrade():
    op.drop_index('ix_feedback_replies_course', 'feedback_replies')
    op.drop_index('ix_feedback_replies_item', 'feedback_replies')
    op.drop_table('feedback_replies')
