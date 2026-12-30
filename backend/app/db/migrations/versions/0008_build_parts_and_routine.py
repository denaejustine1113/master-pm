"""the parts of a build, and the routine that keeps a finished project running

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

Str = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.create_table(
        'buildpart',
        sa.Column('id', Str(), nullable=False),
        sa.Column('project_id', Str(), nullable=False),
        sa.Column('key', Str(), nullable=False),
        sa.Column('name', Str(), nullable=False),
        sa.Column('purpose', sa.Text(), nullable=False),
        sa.Column('maker', Str(), nullable=False),
        sa.Column('needs', sa.JSON(), nullable=False),
        sa.Column('tests', sa.JSON(), nullable=False),
        sa.Column('work', sa.JSON(), nullable=False),
        sa.Column('fix', sa.Text(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('approved_at', sa.DateTime(), nullable=True),
        sa.Column('joined_at', sa.DateTime(), nullable=True),
        sa.Column('removed', sa.Boolean(), nullable=False),
        sa.Column('order_index', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_buildpart_project_id', 'buildpart', ['project_id'])
    op.create_table(
        'build',
        sa.Column('project_id', Str(), nullable=False),
        sa.Column('rules', sa.JSON(), nullable=False),
        sa.Column('tryouts', sa.JSON(), nullable=False),
        sa.Column('turned_on_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('project_id'))
    op.create_table(
        'routine',
        sa.Column('project_id', Str(), nullable=False),
        sa.Column('status', Str(), nullable=False),
        sa.Column('finished', sa.Text(), nullable=False),
        sa.Column('measure', sa.Text(), nullable=False),
        sa.Column('advice', sa.JSON(), nullable=False),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('project_id'))
    op.create_table(
        'routineitem',
        sa.Column('id', Str(), nullable=False),
        sa.Column('project_id', Str(), nullable=False),
        sa.Column('title', Str(), nullable=False),
        sa.Column('who', Str(), nullable=False),
        sa.Column('every', Str(), nullable=False),
        sa.Column('due_on', sa.Date(), nullable=True),
        sa.Column('anchor_day', sa.Integer(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('log', sa.JSON(), nullable=False),
        sa.Column('piece', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_routineitem_project_id', 'routineitem', ['project_id'])
    op.create_table(
        'moneyentry',
        sa.Column('id', Str(), nullable=False),
        sa.Column('project_id', Str(), nullable=False),
        sa.Column('on_date', sa.Date(), nullable=False),
        sa.Column('kind', Str(), nullable=False),
        sa.Column('amount', sa.Float(), nullable=False),
        sa.Column('note', Str(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_moneyentry_project_id', 'moneyentry', ['project_id'])


def downgrade() -> None:
    for t in ('moneyentry', 'routineitem', 'routine', 'build', 'buildpart'):
        op.drop_table(t)
