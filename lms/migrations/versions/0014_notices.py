"""LMS 2.8: Admin › Notify (notices and one row per recipient) and users' email preferences. New tables and one nullable column.

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('email_prefs', sa.JSON(), nullable=True))
    op.create_table(
        'notices',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('category', sa.String(20), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('link', sa.String(500)),
        sa.Column('link_label', sa.String(80)),
        sa.Column('audience', sa.JSON(), nullable=False),
        sa.Column('course_id', sa.Integer(), sa.ForeignKey('courses.id', ondelete='SET NULL')),
        sa.Column('status', sa.String(12), nullable=False, server_default='draft'),
        sa.Column('ai_draft', sa.JSON()),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True)),
    )
    op.create_table(
        'notice_recipients',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('notice_id', sa.Integer(), sa.ForeignKey('notices.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('email', sa.String(200)),
        sa.Column('status', sa.String(10), nullable=False, server_default='queued'),
        sa.Column('error', sa.String(300)),
        sa.Column('sent_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_notice_recipients_notice', 'notice_recipients', ['notice_id'])
    op.create_index('ix_notices_created_by', 'notices', ['created_by', 'created_at'])


def downgrade():
    op.drop_index('ix_notices_created_by', 'notices')
    op.drop_index('ix_notice_recipients_notice', 'notice_recipients')
    op.drop_table('notice_recipients')
    op.drop_table('notices')
    op.drop_column('users', 'email_prefs')
