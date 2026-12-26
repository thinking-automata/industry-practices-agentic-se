"""LMS 2.18.0: a course-wide exam accommodation per student (time multiplier and/or extra minutes, with the reason). Additive.

Revision ID: 0033
Revises: 0032
"""
import sqlalchemy as sa
from alembic import op

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('course_members', sa.Column('exam_multiplier', sa.Float()))
    op.add_column('course_members', sa.Column('exam_extra_minutes', sa.Integer()))
    op.add_column('course_members', sa.Column('exam_reason', sa.Text()))


def downgrade():
    op.drop_column('course_members', 'exam_reason')
    op.drop_column('course_members', 'exam_extra_minutes')
    op.drop_column('course_members', 'exam_multiplier')
