import asyncio

import pytest
import yaml

from app.db.session import close_db
from app.modules.importers.compose import ComposeImportError, build_stack
from tests.test_importer_compose import ENV, FILES, SOURCE, SRC, UUID
from tests.test_importer_safe_supabase import TRIAL_NETWORK, SafeHost
from tests.test_importer_service import _act, _importer, _plan, _run, _tenant_id
from tests.test_importer_service import actions_on as _actions_on

actions_on = _actions_on


def render(doc, *, trial=True):
    return build_stack(yaml.safe_dump(doc), ENV, source_project=UUID, source_dir=SRC,
                       project='mtio-staging', files_dir=FILES, trial=trial,
                       exclude=['mtio-mailer'])


@pytest.mark.parametrize('key,value', [
    ('network_mode', 'host'), ('network_mode', 'service:mtio-db'), ('pid', 'host'),
    ('ipc', 'host'), ('privileged', True), ('cap_add', ['NET_ADMIN']),
    ('extra_hosts', ['host.docker.internal:host-gateway']), ('devices', ['/dev/kvm']),
    ('volumes_from', ['container:other']), ('post_start', [{'command': 'true'}]),
    ('logging', {'driver': 'syslog'}), ('secrets', ['untrusted']),
    ('volumes', ['/var/run/docker.sock:/tmp/docker.sock:ro']),
    ('volumes', ['./config:/code']), ('volumes', ['./config:/code:ro,rshared']),
    ('volumes', [{'type': 'image', 'source': 'example/config:1', 'target': '/config'}]),
])
def test_trial_rejects_host_access_and_daemon_side_effects(key, value):
    doc = yaml.safe_load(SOURCE)
    doc['services']['mtio-web'][key] = value
    with pytest.raises(ComposeImportError, match='trial'):
        render(doc)


def test_internal_network_replaces_all_source_networks_and_ports_only_for_trial():
    doc = yaml.safe_load(SOURCE)
    doc['services']['mtio-web']['ports'] += ['80', '0.0.0.0:9142:443/udp']
    doc['networks']['mtio-net']['name'] = 'source-network'
    trial_yaml, _ = render(doc)
    staged = yaml.safe_load(trial_yaml)
    assert list(staged['networks']) == ['import_trial']
    assert staged['networks']['import_trial'] == {
        'driver': 'bridge', 'internal': True, 'enable_ipv6': False,
        'driver_opts': {'com.docker.network.bridge.gateway_mode_ipv4': 'isolated'},
    }
    for svc in staged['services'].values():
        assert svc['networks'] == ['import_trial']
        assert svc['pull_policy'] == 'never'
        assert 'ports' not in svc and 'labels' not in svc
    normal = yaml.safe_load(render(doc, trial=False)[0])
    assert normal['networks']['mtio-net']['name'] == 'source-network'
    assert '0.0.0.0:9142:443/udp' in normal['services']['mtio-web']['ports']


def test_trial_rejects_volume_driver_options():
    doc = yaml.safe_load(SOURCE)
    doc['volumes'][f'{UUID}_mtio-postgres-data']['driver_opts'] = {'type': 'nfs'}
    with pytest.raises(ComposeImportError, match='custom volume'):
        render(doc)


@pytest.mark.parametrize('failure', [None, 'conflict', 'bad_network', 'old_engine', 'failed_probe'])
def test_trial_stage_is_private_and_verifies_before_start(actions_on, failure):
    async def main():
        fake = SafeHost()
        if failure:
            setattr(fake, failure, True)
        try:
            tenant = await _tenant_id()
            importer = _importer(fake)
            run_id = await _plan(importer, tenant)
            planned = await _run(run_id)
            volume = planned.summary['volumes'][0]
            fake.restore = volume['stage_restore']
            fake.volumes.add(fake.restore)
            fake.labels = {'tetra.import.tenant': tenant, 'tetra.import.run': run_id,
                           'tetra.import.source': volume['source'],
                           'tetra.import.kind': 'verified-postgres-restore'}

            async def no_host_probe(*args, **kwargs):
                pytest.fail('trial must not probe live or published ports')

            importer.probe = importer.upstream_probe = no_host_probe
            fake.calls.clear()
            await _act(importer, tenant, run_id, 'stage')
            staged = await _run(run_id)
            assert staged.state == ('failed' if failure else 'staged'), staged.error
            start = [i for i, a in enumerate(fake.calls) if a[0] == 'compose' and a[-1] == 'start']
            inspect = [i for i, a in enumerate(fake.calls) if a[:2] == ['network', 'inspect']]
            if failure in ('conflict', 'old_engine'):
                assert not any(a[:2] == ['volume', 'create'] or a[0] == 'compose' for a in fake.calls)
            elif failure == 'bad_network':
                assert inspect and not start
            else:
                assert inspect[0] < start[0]
                assert any(a[:3] == ['run', '--rm', '--name'] and TRIAL_NETWORK in a
                           and '--pull=never' in a for a in fake.calls)
            if failure is None:
                assert staged.summary['stage_probe']['mtio-db:5432'] == 'tcp'
                assert 'baseline' not in staged.summary
                assert all('ports' not in s for s in yaml.safe_load(fake.stacks['mtio-staging'])['services'].values())
        finally:
            await close_db()

    asyncio.run(main())
