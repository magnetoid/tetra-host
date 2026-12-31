"""The tables of a new PostgreSQL database, as they were at migration 0033_variables_seen.

Alembic wrote this file once, from the models of that day. It is never changed: what comes later is a migration, and
``alembic/env.py`` runs those after this one. SQLite files don't use it.
"""

from __future__ import annotations

import sqlalchemy as sa

VERSION = "0033_variables_seen"


def create(op) -> None:
    op.create_table('ai_app_codes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('code_hash', sa.String(length=64), nullable=False),
    sa.Column('connection_id', sa.String(length=36), nullable=False),
    sa.Column('redirect_uri', sa.String(length=2000), nullable=False),
    sa.Column('challenge', sa.String(length=128), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ai_app_codes_code_hash'), 'ai_app_codes', ['code_hash'], unique=True)
    op.create_index(op.f('ix_ai_app_codes_connection_id'), 'ai_app_codes', ['connection_id'], unique=False)
    op.create_table('ai_app_tokens',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('connection_id', sa.String(length=36), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('came_from', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('replaced', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ai_app_tokens_came_from'), 'ai_app_tokens', ['came_from'], unique=False)
    op.create_index(op.f('ix_ai_app_tokens_connection_id'), 'ai_app_tokens', ['connection_id'], unique=False)
    op.create_index(op.f('ix_ai_app_tokens_token_hash'), 'ai_app_tokens', ['token_hash'], unique=True)
    op.create_table('ai_usage_events',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('model', sa.String(length=120), nullable=False),
    sa.Column('prompt_tokens', sa.Integer(), nullable=False),
    sa.Column('completion_tokens', sa.Integer(), nullable=False),
    sa.Column('cost_micro_usd', sa.BigInteger(), nullable=False),
    sa.Column('billed_micro_usd', sa.BigInteger(), nullable=False),
    sa.Column('request_id', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ai_usage_events_created_at'), 'ai_usage_events', ['created_at'], unique=False)
    op.create_index(op.f('ix_ai_usage_events_tenant_id'), 'ai_usage_events', ['tenant_id'], unique=False)
    op.create_table('analytics_secret',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('day', sa.String(length=10), nullable=False),
    sa.Column('secret', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('analytics_sites',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'project', name='uq_analytics_sites_tenant_project')
    )
    op.create_table('api_tokens',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('admin_user_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('scope', sa.String(length=10), server_default='full', nullable=False),
    sa.Column('kind', sa.String(length=10), server_default='api', nullable=False),
    sa.Column('client_id', sa.String(length=500), server_default='', nullable=False),
    sa.Column('prefix', sa.String(length=32), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_api_tokens_admin_user_id'), 'api_tokens', ['admin_user_id'], unique=False)
    op.create_index(op.f('ix_api_tokens_tenant_id'), 'api_tokens', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_api_tokens_token_hash'), 'api_tokens', ['token_hash'], unique=True)
    op.create_table('app_env_vars',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('key', sa.String(length=255), nullable=False),
    sa.Column('value', sa.Text(), nullable=False),
    sa.Column('is_secret', sa.Boolean(), nullable=False),
    sa.Column('is_build_time', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'project', 'key', name='uq_app_env_scope_key')
    )
    op.create_index(op.f('ix_app_env_vars_project'), 'app_env_vars', ['project'], unique=False)
    op.create_index(op.f('ix_app_env_vars_tenant_id'), 'app_env_vars', ['tenant_id'], unique=False)
    op.create_table('app_requests',
    sa.Column('site_id', sa.String(length=32), nullable=False),
    sa.Column('hour', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('requests', sa.BigInteger(), nullable=False),
    sa.Column('robots', sa.BigInteger(), nullable=False),
    sa.Column('failed', sa.BigInteger(), nullable=False),
    sa.Column('bytes', sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint('site_id', 'hour')
    )
    op.create_table('app_settings',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('repository', sa.String(length=500), server_default='', nullable=False),
    sa.Column('branch', sa.String(length=120), server_default='', nullable=False),
    sa.Column('folder', sa.String(length=255), server_default='', nullable=False),
    sa.Column('build_command', sa.String(length=500), server_default='', nullable=False),
    sa.Column('start_command', sa.String(length=500), server_default='', nullable=False),
    sa.Column('health_path', sa.String(length=255), server_default='', nullable=False),
    sa.Column('health_seconds', sa.Integer(), server_default='60', nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'project', name='uq_app_settings_tenant_project')
    )
    op.create_table('app_volumes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=255), nullable=False),
    sa.Column('name', sa.String(length=30), nullable=False),
    sa.Column('path', sa.String(length=200), nullable=False),
    sa.Column('attached', sa.Boolean(), nullable=False),
    sa.Column('used', sa.Boolean(), nullable=False),
    sa.Column('copying', sa.Boolean(), nullable=False),
    sa.Column('made_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'project', 'name', name='uq_app_volumes_name')
    )
    op.create_index(op.f('ix_app_volumes_tenant_id'), 'app_volumes', ['tenant_id'], unique=False)
    op.create_table('audit_events',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=True),
    sa.Column('actor_email', sa.String(length=255), nullable=False),
    sa.Column('action', sa.String(length=120), nullable=False),
    sa.Column('target', sa.String(length=255), nullable=False),
    sa.Column('details', sa.Text(), nullable=False),
    sa.Column('through', sa.String(length=120), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_audit_events_tenant_id'), 'audit_events', ['tenant_id'], unique=False)
    op.create_table('backup_mailboxes',
    sa.Column('backup_id', sa.String(length=36), nullable=False),
    sa.Column('address', sa.String(length=255), nullable=False),
    sa.Column('domain', sa.String(length=255), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('messages', sa.Integer(), nullable=False),
    sa.Column('bytes', sa.BigInteger(), nullable=False),
    sa.Column('quota_bytes', sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint('backup_id', 'address')
    )
    op.create_index(op.f('ix_backup_mailboxes_address'), 'backup_mailboxes', ['address'], unique=False)
    op.create_index(op.f('ix_backup_mailboxes_domain'), 'backup_mailboxes', ['domain'], unique=False)
    op.create_table('backup_plans',
    sa.Column('environment_id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('time', sa.String(length=5), nullable=False),
    sa.Column('days_here', sa.Integer(), nullable=False),
    sa.Column('days_away', sa.Integer(), nullable=False),
    sa.Column('paused_apps', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('environment_id')
    )
    op.create_index(op.f('ix_backup_plans_tenant_id'), 'backup_plans', ['tenant_id'], unique=False)
    op.create_table('backup_storage',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('endpoint', sa.String(length=255), nullable=False),
    sa.Column('bucket', sa.String(length=255), nullable=False),
    sa.Column('key_id', sa.String(length=255), nullable=False),
    sa.Column('secret', sa.Text(), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('protected', sa.Boolean(), nullable=False),
    sa.Column('problem', sa.String(length=500), nullable=False),
    sa.Column('recovery_confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('mail_every_hours', sa.Integer(), server_default='6', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('backup_stores',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('secret', sa.Text(), nullable=False),
    sa.Column('ready_here', sa.Boolean(), nullable=False),
    sa.Column('ready_away', sa.Boolean(), nullable=False),
    sa.Column('tidied_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id')
    )
    op.create_table('backups',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('environment_id', sa.String(length=36), nullable=False),
    sa.Column('stack', sa.String(length=160), nullable=False),
    sa.Column('item', sa.String(length=255), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('label', sa.String(length=255), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('step', sa.String(length=20), nullable=False),
    sa.Column('error', sa.String(length=500), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('added_bytes', sa.BigInteger(), nullable=False),
    sa.Column('here_id', sa.String(length=64), nullable=False),
    sa.Column('here_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('away_id', sa.String(length=64), nullable=False),
    sa.Column('away_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('away_status', sa.String(length=20), nullable=False),
    sa.Column('away_error', sa.String(length=500), nullable=False),
    sa.Column('away_tried_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('suspicious', sa.Boolean(), nullable=False),
    sa.Column('restore_status', sa.String(length=20), nullable=False),
    sa.Column('restore_error', sa.String(length=500), nullable=False),
    sa.Column('restore_before_id', sa.String(length=36), nullable=False),
    sa.Column('restored_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('told_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_backups_created_at'), 'backups', ['created_at'], unique=False)
    op.create_index(op.f('ix_backups_environment_id'), 'backups', ['environment_id'], unique=False)
    op.create_index(op.f('ix_backups_stack'), 'backups', ['stack'], unique=False)
    op.create_index(op.f('ix_backups_status'), 'backups', ['status'], unique=False)
    op.create_index(op.f('ix_backups_tenant_id'), 'backups', ['tenant_id'], unique=False)
    op.create_table('credit_transactions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('delta_micro_usd', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('reference', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_credit_transactions_tenant_id'), 'credit_transactions', ['tenant_id'], unique=False)
    op.create_table('database_backups',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('database_id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('filename', sa.String(length=500), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('error', sa.String(length=500), nullable=False),
    sa.Column('restore_status', sa.String(length=20), nullable=False),
    sa.Column('restore_error', sa.String(length=500), nullable=False),
    sa.Column('restored_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_database_backups_database_id'), 'database_backups', ['database_id'], unique=False)
    op.create_index(op.f('ix_database_backups_tenant_id'), 'database_backups', ['tenant_id'], unique=False)
    op.create_table('deploy_hooks',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('git_url', sa.String(length=500), nullable=False),
    sa.Column('ref', sa.String(length=120), nullable=False),
    sa.Column('port', sa.Integer(), nullable=False),
    sa.Column('secret', sa.String(length=255), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('previews', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_deploy_hooks_project'), 'deploy_hooks', ['project'], unique=False)
    op.create_index(op.f('ix_deploy_hooks_tenant_id'), 'deploy_hooks', ['tenant_id'], unique=False)
    op.create_table('deploy_keys',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('repository', sa.String(length=510), nullable=False),
    sa.Column('state', sa.String(length=10), nullable=False),
    sa.Column('public_key', sa.String(length=200), nullable=False),
    sa.Column('private_key', sa.Text(), nullable=False),
    sa.Column('host_key', sa.Text(), nullable=False),
    sa.Column('offered_host_key', sa.Text(), nullable=False),
    sa.Column('made_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'repository', 'state', name='uq_deploy_keys_one_of_each')
    )
    op.create_index(op.f('ix_deploy_keys_tenant_id'), 'deploy_keys', ['tenant_id'], unique=False)
    op.create_table('deployments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('git_url', sa.String(length=500), nullable=False),
    sa.Column('ref', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('builder', sa.String(length=20), nullable=False),
    sa.Column('image', sa.String(length=255), nullable=False),
    sa.Column('commit', sa.String(length=64), nullable=False),
    sa.Column('domain', sa.String(length=255), nullable=False),
    sa.Column('port', sa.Integer(), nullable=False),
    sa.Column('log', sa.Text(), nullable=False),
    sa.Column('error', sa.String(length=500), nullable=False),
    sa.Column('kind', sa.String(length=20), server_default='deployment', nullable=False),
    sa.Column('commit_message', sa.String(length=300), server_default='', nullable=False),
    sa.Column('commit_author', sa.String(length=120), server_default='', nullable=False),
    sa.Column('started_by', sa.String(length=255), server_default='', nullable=False),
    sa.Column('steps', sa.JSON(), server_default='[]', nullable=False),
    sa.Column('live_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('variables_seen', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_deployments_project'), 'deployments', ['project'], unique=False)
    op.create_index(op.f('ix_deployments_tenant_id'), 'deployments', ['tenant_id'], unique=False)
    op.create_table('domains',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('hostname', sa.String(length=255), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('token', sa.String(length=64), nullable=False),
    sa.Column('cf_hostname_id', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('hostname', name='uq_domain_hostname')
    )
    op.create_index(op.f('ix_domains_hostname'), 'domains', ['hostname'], unique=False)
    op.create_index(op.f('ix_domains_project'), 'domains', ['project'], unique=False)
    op.create_index(op.f('ix_domains_tenant_id'), 'domains', ['tenant_id'], unique=False)
    op.create_table('import_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('source_ref', sa.String(length=128), nullable=False),
    sa.Column('project', sa.String(length=63), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('summary', sa.JSON(), nullable=False),
    sa.Column('secret_blob', sa.Text(), nullable=False),
    sa.Column('log', sa.Text(), nullable=False),
    sa.Column('error', sa.String(length=1000), nullable=False),
    sa.Column('created_by', sa.String(length=255), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_import_runs_project'), 'import_runs', ['project'], unique=False)
    op.create_index(op.f('ix_import_runs_source_ref'), 'import_runs', ['source_ref'], unique=False)
    op.create_index(op.f('ix_import_runs_tenant_id'), 'import_runs', ['tenant_id'], unique=False)
    op.create_table('job_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('job_id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('detail', sa.String(length=500), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_job_runs_job_id'), 'job_runs', ['job_id'], unique=False)
    op.create_index(op.f('ix_job_runs_started_at'), 'job_runs', ['started_at'], unique=False)
    op.create_index(op.f('ix_job_runs_tenant_id'), 'job_runs', ['tenant_id'], unique=False)
    op.create_table('kept_data',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('stack', sa.String(length=255), nullable=False),
    sa.Column('environment_id', sa.String(length=36), nullable=False),
    sa.Column('volumes', sa.JSON(), nullable=False),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('stack')
    )
    op.create_index(op.f('ix_kept_data_environment_id'), 'kept_data', ['environment_id'], unique=False)
    op.create_index(op.f('ix_kept_data_tenant_id'), 'kept_data', ['tenant_id'], unique=False)
    op.create_table('mailbox_restores',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('backup_id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('address', sa.String(length=255), nullable=False),
    sa.Column('folder', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error', sa.String(length=500), nullable=False),
    sa.Column('messages', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_mailbox_restores_address'), 'mailbox_restores', ['address'], unique=False)
    op.create_index(op.f('ix_mailbox_restores_status'), 'mailbox_restores', ['status'], unique=False)
    op.create_table('managed_databases',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=63), nullable=False),
    sa.Column('engine', sa.String(length=20), nullable=False),
    sa.Column('version', sa.String(length=20), nullable=False),
    sa.Column('project', sa.String(length=63), nullable=False),
    sa.Column('environment_id', sa.String(length=36), nullable=True),
    sa.Column('secret', sa.Text(), nullable=False),
    sa.Column('backup_cron', sa.String(length=120), nullable=False),
    sa.Column('backup_keep', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project'),
    sa.UniqueConstraint('tenant_id', 'name', name='uq_managed_db_tenant_name')
    )
    op.create_index(op.f('ix_managed_databases_environment_id'), 'managed_databases', ['environment_id'], unique=False)
    op.create_index(op.f('ix_managed_databases_tenant_id'), 'managed_databases', ['tenant_id'], unique=False)
    op.create_table('map_places',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('environment_id', sa.String(length=36), nullable=False),
    sa.Column('card', sa.String(length=200), nullable=False),
    sa.Column('x', sa.Integer(), nullable=False),
    sa.Column('y', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('environment_id', 'card', name='uq_map_places_environment_card')
    )
    op.create_index(op.f('ix_map_places_environment_id'), 'map_places', ['environment_id'], unique=False)
    op.create_index(op.f('ix_map_places_tenant_id'), 'map_places', ['tenant_id'], unique=False)
    op.create_table('notification_channels',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('url', sa.String(length=500), nullable=False),
    sa.Column('secret', sa.String(length=64), nullable=False),
    sa.Column('events', sa.String(length=255), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_status', sa.String(length=60), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_notification_channels_tenant_id'), 'notification_channels', ['tenant_id'], unique=False)
    op.create_table('outgoing_mail',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=True),
    sa.Column('to_address', sa.String(length=255), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('subject', sa.String(length=255), nullable=False),
    sa.Column('body_enc', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('tries', sa.Integer(), nullable=False),
    sa.Column('next_try_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('give_up_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error', sa.String(length=300), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_outgoing_mail_created_at'), 'outgoing_mail', ['created_at'], unique=False)
    op.create_index(op.f('ix_outgoing_mail_status'), 'outgoing_mail', ['status'], unique=False)
    op.create_index(op.f('ix_outgoing_mail_tenant_id'), 'outgoing_mail', ['tenant_id'], unique=False)
    op.create_table('page_views',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('site_id', sa.String(length=32), nullable=False),
    sa.Column('at', sa.BigInteger(), nullable=False),
    sa.Column('path', sa.String(length=500), nullable=False),
    sa.Column('referrer', sa.String(length=255), nullable=False),
    sa.Column('visitor', sa.String(length=32), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_page_views_site_at', 'page_views', ['site_id', 'at'], unique=False)
    op.create_table('panel_mail',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('host', sa.String(length=255), nullable=False),
    sa.Column('port', sa.Integer(), nullable=False),
    sa.Column('security', sa.String(length=10), nullable=False),
    sa.Column('username', sa.String(length=255), nullable=False),
    sa.Column('password_enc', sa.Text(), nullable=False),
    sa.Column('from_address', sa.String(length=255), nullable=False),
    sa.Column('from_name', sa.String(length=120), nullable=False),
    sa.Column('reply_to', sa.String(length=255), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('password_resets',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('admin_id', sa.String(length=36), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash')
    )
    op.create_index(op.f('ix_password_resets_admin_id'), 'password_resets', ['admin_id'], unique=False)
    op.create_table('plans',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('key', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=False),
    sa.Column('price_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=10), nullable=False),
    sa.Column('stripe_price_id', sa.String(length=120), nullable=False),
    sa.Column('max_apps', sa.Integer(), nullable=False),
    sa.Column('max_domains', sa.Integer(), nullable=False),
    sa.Column('max_mailboxes', sa.Integer(), server_default='0', nullable=False),
    sa.Column('mail_storage_mb', sa.Integer(), server_default='0', nullable=False),
    sa.Column('cpu_millicores', sa.Integer(), nullable=False),
    sa.Column('mem_mb', sa.Integer(), nullable=False),
    sa.Column('disk_mb', sa.Integer(), nullable=False),
    sa.Column('is_archived', sa.Boolean(), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_plans_key'), 'plans', ['key'], unique=True)
    op.create_table('plugin_settings',
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('plugin_key', sa.String(length=40), nullable=False),
    sa.Column('values', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('tenant_id', 'plugin_key')
    )
    op.create_table('plugin_state',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('plugin_key', sa.String(length=40), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('changed_by', sa.String(length=255), nullable=False),
    sa.Column('changed_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'plugin_key', name='uq_plugin_state_tenant_key')
    )
    op.create_table('preview_envs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project', sa.String(length=120), nullable=False),
    sa.Column('branch', sa.String(length=200), nullable=False),
    sa.Column('preview_project', sa.String(length=160), nullable=False),
    sa.Column('domain', sa.String(length=255), nullable=False),
    sa.Column('last_deployment_id', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'project', 'branch', name='uq_preview_tenant_project_branch')
    )
    op.create_index(op.f('ix_preview_envs_project'), 'preview_envs', ['project'], unique=False)
    op.create_index(op.f('ix_preview_envs_tenant_id'), 'preview_envs', ['tenant_id'], unique=False)
    op.create_table('pricing_rules',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('offering_key', sa.String(length=120), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=False),
    sa.Column('cost_shape', sa.String(length=20), nullable=False),
    sa.Column('wholesale_cost_cents', sa.Integer(), nullable=False),
    sa.Column('unit', sa.String(length=60), nullable=False),
    sa.Column('rule', sa.String(length=30), nullable=False),
    sa.Column('rule_value', sa.Float(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pricing_rules_offering_key'), 'pricing_rules', ['offering_key'], unique=True)
    op.create_table('reseller_charges',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('offering_key', sa.String(length=120), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=False),
    sa.Column('wholesale_cost_cents', sa.Integer(), nullable=False),
    sa.Column('resale_price_cents', sa.Integer(), nullable=False),
    sa.Column('margin_cents', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_reseller_charges_offering_key'), 'reseller_charges', ['offering_key'], unique=False)
    op.create_index(op.f('ix_reseller_charges_tenant_id'), 'reseller_charges', ['tenant_id'], unique=False)
    op.create_table('router_log_place',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('read_to', sa.String(length=40), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('scheduled_jobs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=True),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('cron', sa.String(length=120), nullable=False),
    sa.Column('url', sa.String(length=2048), nullable=False),
    sa.Column('method', sa.String(length=10), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_status', sa.String(length=20), nullable=False),
    sa.Column('last_detail', sa.String(length=500), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_scheduled_jobs_project_id'), 'scheduled_jobs', ['project_id'], unique=False)
    op.create_index(op.f('ix_scheduled_jobs_tenant_id'), 'scheduled_jobs', ['tenant_id'], unique=False)
    op.create_table('tenant_credits',
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('balance_micro_usd', sa.BigInteger(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('tenant_id')
    )
    op.create_table('unfinished_installs',
    sa.Column('record_id', sa.String(length=36), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('record_id')
    )
    op.create_table('uptime_changes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('monitor_id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_uptime_changes_at'), 'uptime_changes', ['at'], unique=False)
    op.create_index(op.f('ix_uptime_changes_monitor_id'), 'uptime_changes', ['monitor_id'], unique=False)
    op.create_index(op.f('ix_uptime_changes_tenant_id'), 'uptime_changes', ['tenant_id'], unique=False)
    op.create_table('uptime_monitors',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=True),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('url', sa.String(length=2048), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_latency_ms', sa.Integer(), nullable=False),
    sa.Column('last_detail', sa.String(length=255), nullable=False),
    sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
    sa.Column('counting_since', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_uptime_monitors_project_id'), 'uptime_monitors', ['project_id'], unique=False)
    op.create_index(op.f('ix_uptime_monitors_tenant_id'), 'uptime_monitors', ['tenant_id'], unique=False)
    op.create_table('usage_days',
    sa.Column('disk', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('at', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('stack', sa.String(length=255), nullable=False),
    sa.Column('samples', sa.Integer(), nullable=False),
    sa.Column('cpu', sa.BigInteger(), nullable=False),
    sa.Column('memory', sa.BigInteger(), nullable=False),
    sa.Column('memory_most', sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint('tenant_id', 'at', 'stack')
    )
    op.create_index(op.f('ix_usage_days_at'), 'usage_days', ['at'], unique=False)
    op.create_table('usage_hours',
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('at', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('stack', sa.String(length=255), nullable=False),
    sa.Column('samples', sa.Integer(), nullable=False),
    sa.Column('cpu', sa.BigInteger(), nullable=False),
    sa.Column('memory', sa.BigInteger(), nullable=False),
    sa.Column('memory_most', sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint('tenant_id', 'at', 'stack')
    )
    op.create_index(op.f('ix_usage_hours_at'), 'usage_hours', ['at'], unique=False)
    op.create_table('usage_removed_traffic',
    sa.Column('site_id', sa.String(length=32), nullable=False),
    sa.Column('hour', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('bytes', sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint('site_id', 'hour')
    )
    op.create_index(op.f('ix_usage_removed_traffic_tenant_id'), 'usage_removed_traffic', ['tenant_id'], unique=False)
    op.create_table('tenants',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('slug', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('plan_id', sa.String(length=36), nullable=True),
    sa.Column('is_platform_scope', sa.Boolean(), nullable=False),
    sa.Column('signup_ip', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tenants_slug'), 'tenants', ['slug'], unique=True)
    op.create_table('admin_users',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('full_name', sa.String(length=255), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('photo', sa.Text(), server_default='', nullable=False),
    sa.Column('totp_secret', sa.String(length=64), nullable=True),
    sa.Column('totp_enabled', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('totp_backup_codes', sa.Text(), nullable=True),
    sa.Column('totp_last_step', sa.BigInteger(), nullable=True),
    sa.Column('has_password', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_admin_users_email'), 'admin_users', ['email'], unique=True)
    op.create_index(op.f('ix_admin_users_tenant_id'), 'admin_users', ['tenant_id'], unique=False)
    op.create_table('projects',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('slug', sa.String(length=63), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'slug', name='uq_projects_tenant_slug')
    )
    op.create_index(op.f('ix_projects_tenant_id'), 'projects', ['tenant_id'], unique=False)
    op.create_table('tenant_invites',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('invited_by_id', sa.String(length=36), nullable=True),
    sa.Column('accepted_admin_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tenant_invites_email'), 'tenant_invites', ['email'], unique=False)
    op.create_index(op.f('ix_tenant_invites_tenant_id'), 'tenant_invites', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_tenant_invites_token_hash'), 'tenant_invites', ['token_hash'], unique=True)
    op.create_table('tenant_resources',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=False),
    sa.Column('resource_type', sa.String(length=50), nullable=False),
    sa.Column('external_id', sa.String(length=255), nullable=False),
    sa.Column('display_name', sa.String(length=255), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=True),
    sa.Column('cpu_millicores', sa.Integer(), nullable=True),
    sa.Column('mem_mb', sa.Integer(), nullable=True),
    sa.Column('disk_mb', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tenant_resources_external_id'), 'tenant_resources', ['external_id'], unique=False)
    op.create_index('ix_tenant_resources_lookup', 'tenant_resources', ['tenant_id', 'provider', 'resource_type', 'external_id'], unique=False)
    op.create_index(op.f('ix_tenant_resources_project_id'), 'tenant_resources', ['project_id'], unique=False)
    op.create_index(op.f('ix_tenant_resources_provider'), 'tenant_resources', ['provider'], unique=False)
    op.create_index(op.f('ix_tenant_resources_resource_type'), 'tenant_resources', ['resource_type'], unique=False)
    op.create_index(op.f('ix_tenant_resources_tenant_id'), 'tenant_resources', ['tenant_id'], unique=False)
    op.create_table('tenant_sso_configs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('provider_label', sa.String(length=80), nullable=False),
    sa.Column('issuer', sa.String(length=500), nullable=False),
    sa.Column('client_id', sa.String(length=255), nullable=False),
    sa.Column('client_secret_enc', sa.String(length=1000), nullable=False),
    sa.Column('allowed_domains', sa.String(length=500), nullable=False),
    sa.Column('default_role', sa.String(length=20), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tenant_sso_configs_tenant_id'), 'tenant_sso_configs', ['tenant_id'], unique=True)
    op.create_table('environments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('slug', sa.String(length=63), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('main_app_id', sa.String(length=36), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'slug', name='uq_environments_project_slug')
    )
    op.create_index(op.f('ix_environments_project_id'), 'environments', ['project_id'], unique=False)
    op.create_index(op.f('ix_environments_tenant_id'), 'environments', ['tenant_id'], unique=False)
    op.create_table('apps',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('environment_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('driver', sa.String(length=20), nullable=False),
    sa.Column('external_id', sa.String(length=160), nullable=False),
    sa.Column('kind', sa.String(length=20), server_default='app', nullable=False),
    sa.Column('domain', sa.String(length=255), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['environment_id'], ['environments.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'driver', 'external_id', name='uq_apps_tenant_driver_ref')
    )
    op.create_index(op.f('ix_apps_environment_id'), 'apps', ['environment_id'], unique=False)
    op.create_index(op.f('ix_apps_tenant_id'), 'apps', ['tenant_id'], unique=False)
