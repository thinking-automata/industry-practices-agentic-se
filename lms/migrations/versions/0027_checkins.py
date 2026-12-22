"""LMS 2.12.8 (Q-10): the optional weekly check-in (mood 1-5 and a comment) inside the weekly reflection. Additive only.

Revision ID: 0027
Revises: 0026
"""
import sqlalchemy as sa
from alembic import op

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'checkins',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('course_id', sa.Integer(), sa.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('week', sa.Integer(), nullable=False),
        sa.Column('mood', sa.Integer(), nullable=False),
        sa.Column('comment', sa.String(500)),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('course_id', 'user_id', 'week', name='uq_checkin_once'),
    )
    op.create_index('ix_checkins_course_id', 'checkins', ['course_id'])


def downgrade():
    op.drop_table('checkins')
