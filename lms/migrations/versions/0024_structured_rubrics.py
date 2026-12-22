"""LMS 2.12.4 (Q-2): structured rubrics. tasks.rubric_data (criteria x levels, CO tags), submissions.rubric_marks and
submission_versions.rubric_marks (the rubric as marked and the level chosen per criterion). Additive only: nullable JSON
columns; the old text rubric (tasks.rubric) is unchanged.

Revision ID: 0024
Revises: 0023
"""
import sqlalchemy as sa
from alembic import op

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('rubric_data', sa.JSON()))
    op.add_column('submissions', sa.Column('rubric_marks', sa.JSON()))
    op.add_column('submission_versions', sa.Column('rubric_marks', sa.JSON()))


def downgrade():
    op.drop_column('submission_versions', 'rubric_marks')
    op.drop_column('submissions', 'rubric_marks')
    op.drop_column('tasks', 'rubric_data')
