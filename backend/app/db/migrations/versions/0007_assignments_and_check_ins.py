"""assignments for outside agents, their check-ins, and due dates on plan steps

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'assignment',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('project_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('plan_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('step_key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('platform', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('goal', sa.Text(), nullable=False),
        sa.Column('deliverables', sa.JSON(), nullable=False),
        sa.Column('off_limits', sa.JSON(), nullable=False),
        sa.Column('done_when', sa.Text(), nullable=False),
        sa.Column('generates', sa.Boolean(), nullable=False),
        sa.Column('step_text', sa.Text(), nullable=False),
        sa.Column('changes', sa.JSON(), nullable=False),
        sa.Column('accepted', sa.JSON(), nullable=False),
        sa.Column('locked_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['plan.id']),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_assignment_project_id', 'assignment', ['project_id'])
    op.create_index('ix_assignment_plan_id', 'assignment', ['plan_id'])
    op.create_table(
        'checkin',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('project_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('assignment_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('assignment_version', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('filename', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('verdict', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('error', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('cost', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('checked_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignment.id']),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_checkin_project_id', 'checkin', ['project_id'])
    op.create_index('ix_checkin_assignment_id', 'checkin', ['assignment_id'])
    with op.batch_alter_table('planstep') as batch_op:
        batch_op.add_column(sa.Column('due_on', sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('planstep') as batch_op:
        batch_op.drop_column('due_on')
    op.drop_table('checkin')
    op.drop_table('assignment')
