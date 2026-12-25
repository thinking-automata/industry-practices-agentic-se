"""LMS 2.12.15 (S22): TOTP second factor and recovery codes. Additive only.

Revision ID: 0029
Revises: 0028
"""
import sqlalchemy as sa
from alembic import op

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('mfa_secret', sa.LargeBinary()))
    op.add_column('users', sa.Column('mfa_pending', sa.LargeBinary()))
    op.add_column('users', sa.Column('mfa_enabled_at', sa.DateTime(timezone=True)))
    op.add_column('users', sa.Column('mfa_last_step', sa.BigInteger()))
    op.create_table(
        'mfa_recovery_codes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_mfa_recovery_codes_user_id', 'mfa_recovery_codes', ['user_id'])


def downgrade():
    op.drop_table('mfa_recovery_codes')
    for c in ('mfa_last_step', 'mfa_enabled_at', 'mfa_pending', 'mfa_secret'):
        op.drop_column('users', c)
