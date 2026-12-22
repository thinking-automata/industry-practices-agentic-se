"""LMS 2.12.2 (Q-4): return for revision. Earlier versions of a submission are kept in submission_versions; the one-
submission-per-student rule (task, user) stays, so nothing existing changes meaning. Additive only: three columns with
defaults on submissions and one new table. Existing submissions are version 1.

Revision ID: 0022
Revises: 0021
"""
import sqlalchemy as sa
from alembic import op

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('submissions', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('submissions', sa.Column('revision_state', sa.String(12)))
    op.add_column('submissions', sa.Column('revision_due_at', sa.DateTime(timezone=True)))
    op.create_table(
        'submission_versions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('submission_id', sa.Integer(), sa.ForeignKey('submissions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False, server_default=''),
        sa.Column('files', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('submitted_at', sa.DateTime(timezone=True)),
        sa.Column('is_late', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('grade', sa.Float()),
        sa.Column('feedback', sa.Text()),
        sa.Column('graded_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('graded_at', sa.DateTime(timezone=True)),
        sa.Column('returned_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('returned_at', sa.DateTime(timezone=True)),
        sa.Column('return_note', sa.Text()),
        sa.Column('new_due_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('submission_id', 'number', name='uq_submission_version'),
    )
    op.create_index('ix_submission_versions_submission_id', 'submission_versions', ['submission_id'])


def downgrade():
    op.drop_table('submission_versions')
    op.drop_column('submissions', 'revision_due_at')
    op.drop_column('submissions', 'revision_state')
    op.drop_column('submissions', 'version')
