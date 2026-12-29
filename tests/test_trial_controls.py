import asyncio
import json

import pytest
import yaml
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.db.session import close_db
from app.models import AuditEvent, ImportRun
from app.modules.console import imports_api
from app.modules.importers import trial_controls as trial
from tests.plugin_people import seed_people, team_id
from tests.test_console_imports import API, seed_runs
from tests.test_importer_safe_supabase import TRIAL_NETWORK, TRIAL_PROJECT, SafeHost
from tests.test_importer_service import _act, _importer, _plan, _run, _tenant_id
from tests.test_importer_service import actions_on as _actions_on
from tests.test_plugin_guards import switch_off

actions_on = _actions_on
NET_ID = 'f' * 64


class TrialDocker:
    def __init__(self, run_id, tenant_id, project='shop-staging', specs=None):
        if specs is None:
            specs = {'web': {'image': 'nginx'}, 'db': {'image': 'postgres'},
                     'worker': {'image': 'redis'}}
        self.commands = []
        self.network = f'{project}_import_trial'
        self.ids = {name: f'{i:064x}' for i, name in enumerate(specs, 1)}
        labels = {trial.PROJECT: project, trial.RUN: run_id, trial.TENANT: tenant_id}
        self.net = {'Name': self.network, 'Id': NET_ID, 'Driver': 'bridge', 'Scope': 'local',
                    'Internal': True, 'EnableIPv6': False,
                    'Options': {'com.docker.network.bridge.gateway_mode_ipv4': 'isolated'},
                    'Labels': {**labels, 'com.docker.compose.network': 'import_trial'},
                    'Containers': dict.fromkeys(self.ids.values(), {})}
        self.containers = {cid: {
            'Id': cid, 'Config': {'Image': specs[name]['image'], 'Labels': {
                **labels, trial.SERVICE: name, 'com.docker.compose.oneoff': 'False'}},
            'HostConfig': {'NetworkMode': self.network, 'Privileged': False,
                           'PublishAllPorts': False, 'PortBindings': {}},
            'NetworkSettings': {'Ports': {'80/tcp': None}, 'Networks': {self.network: {'NetworkID': NET_ID}}},
            'State': {'Status': 'running', 'Running': True, 'Paused': False, 'Restarting': False},
            'Mounts': [
                {'Type': 'bind' if isinstance(mount, str) and mount.startswith('/') else 'volume',
                 'RW': not isinstance(mount, str) or not mount.endswith(':ro')}
                for mount in specs[name].get('volumes', [])
            ],
        } for name, cid in self.ids.items()}

    async def _docker(self, *args, **kwargs):
        self.commands.append(args)
        if args[:3] == ('network', 'inspect', '--'):
            assert args[3] in (NET_ID, self.network)
            return json.dumps([self.net])
        if args[:3] == ('container', 'inspect', '--'):
            return json.dumps([self.containers[cid] for cid in args[3:]])
        if args[:3] == ('container', 'restart', '--'):
            assert len(args) == 4 and args[3] == self.ids['web']
            return args[3] + '\n'
        if args[:1] == ('compose',):
            assert args[-6:-1] == ('ps', '--all', '--quiet', '--no-trunc', '--')
            return self.ids[args[-1]] + '\n'
        pytest.fail(f'unexpected Docker command: {args}')

    @property
    def restarts(self):
        return [args[-1] for args in self.commands if args[:2] == ('container', 'restart')]


async def attach_trial():
    tenant = await team_id('acme')
    async with session_scope() as session:
        run = await session.get(ImportRun, 'acme-run')
        run.state = 'staged'
        docker = TrialDocker(run.id, tenant)
        # Deliberately nominate data services too: the inspect-side policy must veto them.
        run.summary = {**run.summary, trial.KEY: {'network': NET_ID, 'containers': docker.ids,
                                                  'restartable': ['web', 'db', 'worker']}}
    return docker


def test_restart_is_tenant_admin_only_guarded_and_audited(client, monkeypatch):
    people = seed_people(client)
    asyncio.run(seed_runs())
    docker = asyncio.run(attach_trial())
    monkeypatch.setattr(imports_api, 'DockerEngine', lambda: docker)
    settings = get_settings()
    monkeypatch.setattr(settings, 'enable_provider_actions', True)
    detail = f'{API}/acme-run'
    url = f'{detail}/services/web/restart'
    assert client.post(url).status_code == 401
    assert client.post(url, headers=people.member).status_code == 403
    assert client.post(url, headers=people.other).status_code == 404
    assert client.post(url, headers=people.platform).status_code == 404
    assert docker.commands == []
    assert client.get(detail, headers=people.admin).json()['controls'] == {'web': ['restart']}
    member = client.get(detail, headers=people.member).json()
    assert 'controls' not in member and member['service_states']['web'] == 'Running'
    assert client.post(f'{detail}/services/db/restart', headers=people.owner).status_code == 409
    assert client.post(f'{detail}/services/worker/restart', headers=people.owner).status_code == 409
    assert client.post(f'{detail}/services/{docker.ids["web"]}/restart', headers=people.owner).status_code == 409
    assert client.post(f'{API}/platform-staged/services/web/restart', headers=people.platform).status_code == 409
    assert client.post(f'{API}/platform-run/services/web/restart', headers=people.platform).status_code == 409
    assert docker.restarts == []
    monkeypatch.setattr(settings, 'enable_provider_actions', False)
    assert client.post(url, headers=people.admin).status_code == 403
    assert 'controls' not in client.get(detail, headers=people.admin).json()
    monkeypatch.setattr(settings, 'enable_provider_actions', True)
    assert client.post(url, headers=people.admin, json={'container_id': '0' * 64}).status_code == 204
    assert docker.restarts == [docker.ids['web']]
    assert docker.ids['web'] not in client.get(detail, headers=people.admin).text
    switch_off('importers')
    assert client.post(url, headers=people.admin).status_code == 404
    assert 'controls' not in client.get(detail, headers=people.admin).json()

    async def audited():
        async with session_scope() as session:
            row = await session.scalar(select(AuditEvent).where(AuditEvent.action == 'import.service.restart'))
            assert (row.actor_email, row.target, row.details) == ('admin@acme.example', 'shop', 'acme-run/web')

    asyncio.run(audited())


@pytest.mark.parametrize('drift', ['container', 'run', 'tenant', 'service', 'project', 'network', 'attachment',
                                  'foreign', 'published', 'stopped', 'mount', 'data_port'])
def test_identity_or_eligibility_drift_withdraws_restart(client, monkeypatch, drift):
    people = seed_people(client)
    asyncio.run(seed_runs())
    docker = asyncio.run(attach_trial())
    monkeypatch.setattr(imports_api, 'DockerEngine', lambda: docker)
    monkeypatch.setattr(get_settings(), 'enable_provider_actions', True)
    detail = f'{API}/acme-run'
    assert client.get(detail, headers=people.owner).json()['controls'] == {'web': ['restart']}
    cid = docker.ids['web']
    item = docker.containers[cid]
    if drift == 'container':
        item['Id'] = '9' * 64
    elif drift in {'run', 'tenant', 'service', 'project'}:
        item['Config']['Labels'][getattr(trial, drift.upper())] = 'other'
    elif drift == 'network':
        docker.net['Id'] = '9' * 64
    elif drift == 'attachment':
        item['NetworkSettings']['Networks']['outside'] = {}
    elif drift == 'foreign':
        docker.net['Containers']['9' * 64] = {}
    elif drift == 'published':
        item['NetworkSettings']['Ports']['80/tcp'] = [{'HostPort': '8080'}]
    elif drift == 'stopped':
        item['State'].update(Status='exited', Running=False)
        docker.net['Containers'].pop(cid)
    elif drift == 'data_port':
        item['Config']['ExposedPorts'] = {'6379/tcp': {}}
    else:
        item['Mounts'] = [{'Type': 'volume', 'RW': True}]
    after = client.get(detail, headers=people.owner).json()
    assert 'controls' not in after
    if drift == 'stopped':
        assert after['service_states']['web'] == 'Stopped'
    assert client.post(f'{detail}/services/web/restart', headers=people.owner).status_code == 409
    assert docker.restarts == []


class AttestingHost(SafeHost):
    evidence = None

    async def __call__(self, argv, stdin, env):
        args = argv[1:]
        if args[:3] == ['compose', '-p', TRIAL_PROJECT] and 'ps' in args:
            if self.evidence is None:
                doc = yaml.safe_load(self.stacks[TRIAL_PROJECT])
                labels = doc['networks']['import_trial']['labels']
                for spec in doc['services'].values():
                    assert spec['labels'] == labels
                assert labels == {trial.RUN: self.labels[trial.RUN], trial.TENANT: self.labels[trial.TENANT]}
                self.evidence = TrialDocker(labels[trial.RUN], labels[trial.TENANT], TRIAL_PROJECT, doc['services'])
            assert stdin == self.stacks[TRIAL_PROJECT]
            return 0, await self.evidence._docker(*args), ''
        if args[:3] in (['network', 'inspect', '--'], ['container', 'inspect', '--']):
            if self.drift and args[:2] == ['container', 'inspect']:
                return 0, '[]', ''
            return 0, await self.evidence._docker(*args), ''
        return await super().__call__(argv, stdin, env)


@pytest.mark.parametrize('drift', [False, True])
def test_successful_private_stage_captures_immutable_ids_or_remains_unmanaged(actions_on, drift):
    async def main():
        host = AttestingHost()
        host.drift = drift
        try:
            tenant = await _tenant_id()
            importer = _importer(host)
            run_id = await _plan(importer, tenant)
            planned = await _run(run_id)
            vol = planned.summary['volumes'][0]
            host.restore = vol['stage_restore']
            host.volumes.add(host.restore)
            host.labels = {trial.TENANT: tenant, trial.RUN: run_id, 'tetra.import.source': vol['source'],
                           'tetra.import.kind': 'verified-postgres-restore'}
            await _act(importer, tenant, run_id, 'stage')
            run = await _run(run_id)
            assert run.state == 'staged', run.error
            assert host.evidence.network == TRIAL_NETWORK
            if drift:
                assert trial.KEY not in run.summary
            else:
                assert run.summary[trial.KEY]['containers'] == host.evidence.ids
                assert run.summary[trial.KEY]['network'] == NET_ID
                assert 'mtio-db' not in run.summary[trial.KEY]['restartable']
                assert set(run.summary[trial.KEY]['restartable']) == {'mtio-web', 'mtio-kong'}
        finally:
            await close_db()

    asyncio.run(main())
