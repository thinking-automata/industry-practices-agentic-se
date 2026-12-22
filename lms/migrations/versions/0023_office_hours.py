"""LMS 2.12.3 (Q-3): office-hour booking: slots teachers publish and the students' bookings. Additive only.

Revision ID: 0023
Revises: 0022
"""
import sqlalchemy as sa
from alembic import op

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'office_slots',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('course_id', sa.Integer(), sa.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False),
        sa.Column('staff_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False, server_default='15'),
        sa.Column('mode', sa.String(10), nullable=False, server_default='in_person'),
        sa.Column('place', sa.String(300)),
        sa.Column('capacity', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('note', sa.String(300)),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_office_slots_course_id', 'office_slots', ['course_id'])
    op.create_index('ix_office_slots_starts_at', 'office_slots', ['starts_at'])
    op.create_table(
        'office_bookings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('slot_id', sa.Integer(), sa.ForeignKey('office_slots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('student_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('note', sa.String(500)),
        sa.Column('status', sa.String(10), nullable=False, server_default='booked'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('cancelled_at', sa.DateTime(timezone=True)),
        sa.Column('marked_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.UniqueConstraint('slot_id', 'student_id', name='uq_office_booking'),
    )
    op.create_index('ix_office_bookings_slot_id', 'office_bookings', ['slot_id'])
    op.create_index('ix_office_bookings_student_id', 'office_bookings', ['student_id'])


def downgrade():
    op.drop_table('office_bookings')
    op.drop_table('office_slots')
