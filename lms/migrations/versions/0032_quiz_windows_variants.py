"""LMS 2.17.0 (timed quizzes and central exams): a fixed exam window, per-student accommodations, make-up variants for chosen
students and a random question pool. Additive only.

Revision ID: 0032
Revises: 0031
"""
import sqlalchemy as sa
from alembic import op

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('quizzes', sa.Column('fixed_window', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('quizzes', sa.Column('audience', sa.JSON()))
    op.add_column('quizzes', sa.Column('replaces_id', sa.Integer(), sa.ForeignKey('quizzes.id', ondelete='SET NULL')))
    op.add_column('quizzes', sa.Column('pool_size', sa.Integer()))
    op.create_table(
        'quiz_accommodations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('quiz_id', sa.Integer(), sa.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('extra_minutes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('until', sa.DateTime(timezone=True)),
        sa.Column('reason', sa.Text(), nullable=False, server_default=''),
        sa.Column('advice', sa.String(10)),
        sa.Column('granted_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('granted_at', sa.DateTime(timezone=True)),
        sa.UniqueConstraint('quiz_id', 'user_id', name='uq_quiz_accommodation'),
    )


def downgrade():
    op.drop_table('quiz_accommodations')
    op.drop_column('quizzes', 'pool_size')
    op.drop_column('quizzes', 'replaces_id')
    op.drop_column('quizzes', 'audience')
    op.drop_column('quizzes', 'fixed_window')
