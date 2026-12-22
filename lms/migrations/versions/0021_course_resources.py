"""LMS 2.12.1 (Q-6): files and links as course materials, per week, required or optional. Additive only.

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'course_resources',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('course_id', sa.Integer(), sa.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False),
        sa.Column('week', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(8), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('url', sa.String(500)),
        sa.Column('original_name', sa.String(255)),
        sa.Column('stored_name', sa.String(255)),
        sa.Column('size', sa.Integer()),
        sa.Column('sha256', sa.String(64)),
        sa.Column('required', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('position', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_course_resources_course_id', 'course_resources', ['course_id'])


def downgrade():
    op.drop_table('course_resources')
