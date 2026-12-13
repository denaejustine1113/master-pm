"""single-owner auth, approval attribution, awaiting_approval -> pending_approval

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa
import sqlmodel


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'user',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('username', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('display_name', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('password_hash', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('role', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('password_changed_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_user_username', 'user', ['username'], unique=True)
    op.create_table(
        'authsession',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('token_hash', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('user_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('revoked', sa.Boolean(), nullable=False),
        sa.Column('ip', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('user_agent', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_authsession_token_hash', 'authsession', ['token_hash'], unique=True)
    op.create_index('ix_authsession_user_id', 'authsession', ['user_id'], unique=False)
    with op.batch_alter_table('approval', schema=None) as b:
        b.add_column(sa.Column('decided_by_user_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        b.add_column(sa.Column('client_ip', sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default=''))
    op.execute("UPDATE action SET status = 'pending_approval' WHERE status = 'awaiting_approval'")


def downgrade() -> None:
    op.execute("UPDATE action SET status = 'awaiting_approval' WHERE status = 'pending_approval'")
    with op.batch_alter_table('approval', schema=None) as b:
        b.drop_column('client_ip')
        b.drop_column('decided_by_user_id')
    op.drop_index('ix_authsession_user_id', table_name='authsession')
    op.drop_index('ix_authsession_token_hash', table_name='authsession')
    op.drop_table('authsession')
    op.drop_index('ix_user_username', table_name='user')
    op.drop_table('user')
