import asyncio
import json
import subprocess

import pytest
import yaml

from app.db.session import close_db, session_scope
from app.models import ImportRun
from app.modules.importers.host import _PGDATA_CHECK
from app.modules.importers.service import ImporterError
from tests.test_importer_compose import SOURCE
from tests.test_importer_service import (
    UUID,
    FakeHost,
    _act,
    _importer,
    _plan,
    _run,
    _tenant_id,
)
from tests.test_importer_service import actions_on as _actions_on

actions_on = _actions_on

IMAGE = 'sha256:' + 'a' * 64


class SafeHost(FakeHost):
    source = SOURCE
    restore = None
    labels = {}
    attached = False
    valid_pgdata = True
    full = False
    image_id = IMAGE
    kong_count = 1
    options = None

    async def __call__(self, argv, stdin, env):
        args = argv[1:]
        if args[0] == 'ps' and any('com.docker.compose.service=' in a for a in args):
            return 0, '\n'.join(['b' * 64] * self.kong_count), ''
        if args[:2] == ['container', 'inspect']:
            return 0, json.dumps([True, IMAGE]), ''
        if args[:2] == ['image', 'inspect'] and args[-1] == IMAGE:
            return 0, self.image_id, ''
        if args[:2] == ['volume', 'inspect'] and args[-1] == self.restore:
            return 0, json.dumps([{'Name': self.restore, 'Driver': 'local', 'Scope': 'local',
                                   'Options': self.options, 'Labels': self.labels}]), ''
        if args[0] == 'ps' and f'volume={self.restore}' in args:
            return 0, 'attached' if self.attached else '', ''
        if args[:2] == ['run', '--rm'] and any(f'src={self.restore},dst=/pg,' in a for a in args):
            return (0, '', '') if self.valid_pgdata else (1, '', 'invalid PGDATA')
        if self.full and args[:2] == ['run', '--rm'] and any(a.endswith(':/to') for a in args):
            return 1, '', 'No space left on device'
        return await super().__call__(argv, stdin, env)


@pytest.mark.parametrize('condition', [
    'missing', 'wrong_tenant', 'wrong_run', 'wrong_source', 'attached', 'bad_pgdata',
    'image_drift', 'driver_alias', 'existing_target', 'full_disk', 'valid',
])
def test_safe_stage_and_cutover(actions_on, condition):
    fake = SafeHost()
    fake.images.remove('kong:2.8.1')

    async def main():
        try:
            tenant = await _tenant_id()
            importer = _importer(fake)
            run_id = await _plan(importer, tenant)
            run = await _run(run_id)
            assert run.summary['image_overrides']['mtio-kong'] == IMAGE
            vol = run.summary['volumes'][0]
            if condition != 'missing':
                fake.restore = vol['stage_restore']
                fake.volumes.add(fake.restore)
                fake.labels = {
                    'tetra.import.tenant': 'wrong' if condition == 'wrong_tenant' else tenant,
                    'tetra.import.run': 'wrong' if condition == 'wrong_run' else run_id,
                    'tetra.import.source': 'wrong' if condition == 'wrong_source' else vol['source'],
                    'tetra.import.kind': 'verified-postgres-restore',
                }
            fake.attached = condition == 'attached'
            fake.full = condition == 'full_disk'
            fake.valid_pgdata = condition != 'bad_pgdata'
            if condition == 'image_drift':
                fake.image_id = 'sha256:' + 'c' * 64
            if condition == 'driver_alias':
                fake.options = {'type': 'none', 'o': 'bind', 'device': '/somewhere'}
            if condition == 'existing_target':
                fake.volumes.add(vol['stage_target'])
            await _act(importer, tenant, run_id, 'stage')
            assert not any(f"{vol['source']}:/from:ro" in a for a in fake.calls)
            if condition == 'valid':
                assert (await _run(run_id)).state == 'staged'
                assert any(f'{fake.restore}:/from:ro' in a for a in fake.calls)
                kong = yaml.safe_load(fake.stacks['mtio-staging'])['services']['mtio-kong']
                assert kong['image'] == IMAGE and kong['pull_policy'] == 'never'
            else:
                assert (await _run(run_id)).state == 'failed'
                assert 'mtio-staging' not in fake.stacks
                made = any(a[:2] == ['volume', 'create'] for a in fake.calls)
                assert made == (condition == 'full_disk')
                # What a copy that failed left is the import's own, so it can be planned again. The
                # trial then says what to clear.
                if made:
                    again = await _plan(importer, tenant)
                    await _act(importer, tenant, again, 'stage')
                    assert 'Remove old trial volumes' in (await _run(again)).error
            with pytest.raises(ImporterError, match='PostgreSQL cutover'):
                await _act(importer, tenant, run_id, 'cutover')
            assert not any(a[:4] == ['compose', '-p', UUID, 'stop'] for a in fake.calls)
        finally:
            await close_db()

    asyncio.run(main())


def test_plan_rejects_second_key_for_live_postgres_volume(actions_on):
    fake = SafeHost()
    live = f'{UUID}_mtio-postgres-data'
    compose = yaml.safe_load(SOURCE)
    compose['volumes']['duplicate'] = {'name': live}
    compose['services']['mtio-web']['volumes'] = ['duplicate:/data']
    fake.source = yaml.safe_dump(compose)

    async def main():
        try:
            tenant = await _tenant_id()
            with pytest.raises(ImporterError, match='multiple Compose volume keys'):
                await _plan(_importer(fake), tenant)
            assert not any(
                arg.startswith((f'{live}:', f'type=volume,src={live},'))
                for args in fake.calls if args[0] == 'run' for arg in args
            )
        finally:
            await close_db()

    asyncio.run(main())


@pytest.mark.parametrize('kong_count', [0, 2])
def test_plan_rejects_absent_or_ambiguous_kong(actions_on, kong_count):
    fake = SafeHost()
    fake.kong_count = kong_count

    async def main():
        try:
            tenant = await _tenant_id()
            with pytest.raises(ImporterError, match='running Kong'):
                await _plan(_importer(fake), tenant)
        finally:
            await close_db()

    asyncio.run(main())


def test_legacy_worker_rejects_cutover_and_stage(actions_on):
    fake = SafeHost()

    async def main():
        try:
            tenant = await _tenant_id()
            importer = _importer(fake)
            run_id = await _plan(importer, tenant)
            async with session_scope() as session:
                run = await session.get(ImportRun, run_id)
                summary = dict(run.summary)
                summary.pop('kong_images')
                summary['volumes'] = [
                    {k: v for k, v in vol.items() if k != 'stage_restore'}
                    for vol in summary['volumes']
                ]
                run.summary = summary
                run.state = 'cutting_over'
            fake.calls.clear()
            await importer.execute(run_id, 'cutover')
            assert 'PostgreSQL cutover' in (await _run(run_id)).error
            assert not fake.calls
            await _act(importer, tenant, run_id, 'stage')
            assert 'Replan' in (await _run(run_id)).error
            assert not fake.calls
        finally:
            await close_db()

    asyncio.run(main())


def test_kong_route_fallback_uses_immutable_id(actions_on):
    class RoutedSafeHost(SafeHost):
        source = SOURCE.replace(
            "ports:\n      - '127.0.0.1:${KONG_HTTP_PORT:-9141}:8000'",
            'labels:\n      traefik.http.routers.kong.rule: "Host(`kong.example.test`)"',
        )

        async def __call__(self, argv, stdin, env):
            args = argv[1:]
            if args[:2] == ['image', 'inspect'] and 'ExposedPorts' in args[-2]:
                assert args[-1] == IMAGE
                return 0, '{"8000/tcp": {}}', ''
            if args[:2] == ['port', 'coolify-proxy']:
                return 0, '127.0.0.1:443', ''
            return await super().__call__(argv, stdin, env)

    async def main():
        try:
            tenant = await _tenant_id()
            fake = RoutedSafeHost()
            fake.images.remove('kong:2.8.1')
            run_id = await _plan(_importer(fake), tenant)
            run = await _run(run_id)
            assert run.summary['routes'][0]['container_port'] == 8000
            assert run.summary['kong_images']['mtio-kong'] == IMAGE
        finally:
            await close_db()

    asyncio.run(main())



def test_restore_shell_check_rejects_pid_and_symlinks(tmp_path):
    pg = tmp_path / 'pg'
    for directory in ('global', 'base', 'pg_wal'):
        (pg / directory).mkdir(parents=True)
    (pg / 'PG_VERSION').write_text('15\n')
    (pg / 'global' / 'pg_control').write_bytes(b'fixture')

    def check():
        return subprocess.run(['/bin/sh', '-c', _PGDATA_CHECK, 'sh', str(pg)], check=False).returncode

    assert check() == 0
    pid = pg / 'postmaster.pid'
    pid.touch()
    assert check() != 0
    pid.unlink()
    (pg / 'external-wal').symlink_to(tmp_path)
    assert check() != 0
