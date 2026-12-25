"""LMS 2.12.14 (S4, S6): server-side sessions, and course_members.linked. The signed cookie names a session row; logout deletes it, and every session has an
absolute end. Additive only.

Revision ID: 0028
Revises: 0027
"""
import sqlalchemy as sa
from alembic import op

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'user_sessions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_user_sessions_user_id', 'user_sessions', ['user_id'])
    # S6: memberships a teacher made by linking an account that already existed
    op.add_column('course_members', sa.Column('linked', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('course_members', 'linked')
    op.drop_table('user_sessions')
