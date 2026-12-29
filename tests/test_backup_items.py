"""What an app holds: which containers are databases, and which volumes are copied as files."""

import asyncio
import json
import shutil
import subprocess

import pytest

from app.db import session_scope
from app.models import (
    Environment,
    PreviewEnv,
    Tenant,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.modules.backups.items import items_of, stacks_in
from app.services.app_databases import MAY_NOT_RESTORE, found_database, note_about
from app.services.docker_engine import DockerEngine

PG = "/var/lib/postgresql/data"


@pytest.mark.parametrize("image,kind", [
    ("postgres:16", "postgres"), ("supabase/postgres:15.1.0.147", "postgres"),
    ("postgis/postgis", "postgres"), ("pgvector/pgvector:pg17", "postgres"),
    ("registry.test:5000/team/postgres@sha256:" + "a" * 64, "postgres"),
    ("mysql:8.4", "mysql"), ("mariadb:11", "mysql"),
])
def test_databases_are_known_by_their_image(image, kind):
    assert found_database(image, {}, []).kind == kind


@pytest.mark.parametrize("image", [
    "postgrest/postgrest", "prometheuscommunity/postgres-exporter", "wordpress:6", "redis:7",
])
def test_what_only_talks_to_a_database_is_not_one(image):
    assert found_database(image, {}, ["/data"]) is None


def test_an_image_known_only_by_its_number_is_known_by_its_volume():
    number = "sha256:" + "0a" * 32
    assert found_database(number, {}, [PG]).kind == "postgres"
    assert found_database(number, {}, ["/var/lib/mysql"]).kind == "mysql"
    assert found_database(number, {}, ["/var/www"]) is None


def test_postgres_is_copied_as_the_user_the_container_names():
    assert found_database("postgres:16", {"POSTGRES_USER": "shop"}, []).user == "shop"
    assert found_database("postgres:16", {}, []).user == "postgres"


def test_no_password_is_in_a_script():
    env = {"POSTGRES_PASSWORD": "hunter2", "MYSQL_ROOT_PASSWORD": "hunter2"}
    for image in ("postgres:16", "mysql:8.4"):
        found = found_database(image, env, [])
        assert "hunter2" not in found.dump_script + found.restore_script


@pytest.mark.parametrize("image", ["postgres:16", "mysql:8.4"])
def test_the_scripts_are_shell_that_can_be_read(image):
    found = found_database(image, {}, [])
    for script in (found.dump_script, found.restore_script):
        subprocess.run([shutil.which("sh"), "-n", "-c", script], check=True)


def pretend(folder, name, script):
    path = folder / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)


def shell(script, folder, **env):
    return subprocess.run(
        ["/bin/sh", "-c", script], env={"PATH": f"{folder}:/usr/bin:/bin", **env},
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )


def test_every_postgres_database_is_copied_after_the_roles(tmp_path):
    pretend(tmp_path, "pg_dumpall", 'echo "CREATE ROLE shop;"; echo "ALTER ROLE shop WITH LOGIN;"')
    pretend(tmp_path, "psql", 'case "$*" in *pg_roles*) echo "MAKE ROLES";; *) echo "my shop"; echo other;; esac')
    pretend(tmp_path, "pg_dump", 'echo "as $PGUSER: $*"')
    done = shell(found_database("postgres:16", {}, []).dump_script, tmp_path, POSTGRES_USER="shop")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    # The plain CREATE ROLE would stop a restore, because the role is there already.
    assert lines[:2] == ["MAKE ROLES", "ALTER ROLE shop WITH LOGIN;"]
    assert [line.split("-d ")[1] for line in lines[2:]] == ["my shop", "other"]
    assert all(line.startswith("as shop: ") for line in lines[2:])


@pytest.mark.parametrize("broken", ["pg_dumpall", "psql", "pg_dump"])
def test_a_copy_that_breaks_off_says_so(tmp_path, broken):
    for name in ("pg_dumpall", "psql", "pg_dump"):
        pretend(tmp_path, name, "exit 1" if name == broken else "echo one")
    assert shell(found_database("postgres:16", {}, []).dump_script, tmp_path).returncode != 0


def test_mysql_copies_everything_with_its_password_in_the_environment(tmp_path):
    pretend(tmp_path, "mysqldump", 'echo "$MYSQL_PWD: $*"')
    done = shell(found_database("mysql:8.4", {}, []).dump_script, tmp_path, MYSQL_ROOT_PASSWORD="pw")
    said, _, asked = done.stdout.strip().partition(": ")
    assert said == "pw" and "pw" not in asked
    for option in ("--all-databases", "--routines", "--triggers", "--events"):
        assert option in asked


def container(service, image, *mounts, env=()):
    return {
        "Config": {"Image": image, "Env": list(env), "Labels": {"com.docker.compose.service": service}},
        "Mounts": [
            {"Type": kind, "Name": name, "Destination": folder} for kind, name, folder in mounts
        ],
    }


def look(*containers):
    async def runner(argv, stdin, env):
        if "ps" in argv:
            return 0, json.dumps([{"ID": str(n)} for n, _ in enumerate(containers)]), ""
        return 0, json.dumps(containers), ""

    return asyncio.run(items_of(DockerEngine(runner=runner), "shop"))


def test_an_app_has_its_database_first_and_then_its_files():
    found = look(
        container("web", "shop:1", ("volume", "shop_uploads", "/app/uploads"), ("bind", "", "/etc/shop")),
        container("worker", "shop:1", ("volume", "shop_uploads", "/work")),
        container("db", "postgres:16", ("volume", "shop_db", PG)),
    )
    assert [(i.key, i.kind, i.label) for i in found] == [
        ("database:db", "postgres", "db (Postgres)"),
        ("files:shop_uploads", "files", "web files, /app/uploads"),
    ]
    assert found[0].volume == "shop_db"


def test_the_data_of_a_database_isnt_copied_through_another_service_either():
    found = look(
        container("adminer", "adminer", ("volume", "shop_db", "/look")),
        container("db", "postgres:16", ("volume", "shop_db", PG), ("volume", "shop_conf", "/etc/pg")),
    )
    assert [i.key for i in found] == ["database:db", "files:shop_conf"]


def test_a_detached_volume_of_an_app_from_git_isnt_copied_until_it_is_attached_again():
    import yaml

    from app.modules.deploys.version import compose_for_image
    from app.services.app_volumes import Volume

    def items(attached: bool) -> list[str]:
        compose = yaml.safe_load(
            compose_for_image("shop:1", 3000, volumes=[Volume("uploads", "/app/uploads", attached=attached)])
        )
        kept = [("volume", f"shop_{m['source']}", m["target"]) for m in compose["services"]["app"].get("volumes", [])]
        return [i.key for i in look(container("app", "shop:1", *kept))]

    # The key is the same as before, so a backup from then can be restored.
    assert items(True) == ["files:shop_uploads"] and items(False) == []


def test_an_app_without_containers_or_data_has_nothing():
    assert look() == [] and look(container("web", "shop:1")) == []


def test_files_of_an_unknown_database_are_noted():
    assert note_about(["PG_VERSION", "base"]) == MAY_NOT_RESTORE == note_about(["ibdata1"])
    assert note_about(["photo.jpg"]) == ""


def test_only_the_apps_of_the_environment_count(client):
    async def scenario():
        async with session_scope() as session:
            tenant = Tenant(name="Acme", slug="acme")
            session.add(tenant)
            await session.flush()
            project = WorkspaceProject(tenant_id=tenant.id, slug="shop", name="Shop")
            session.add(project)
            await session.flush()
            places = {
                kind: Environment(
                    tenant_id=tenant.id, project_id=project.id, slug=kind, name=kind, kind=kind
                )
                for kind in ("production", "preview")
            }
            session.add_all(places.values())
            await session.flush()

            def service(name, place="production", kind="app"):
                return WorkspaceApp(
                    tenant_id=tenant.id, environment_id=places[place].id, name=name,
                    driver="engine", external_id=name, kind=kind,
                )

            session.add_all([
                service("shop"), service("shop_domains"), service("shop_next-1234abcd"),
                service("shop-pr-1"), service("orders", kind="database"), service("try", "preview"),
                service("never-live"),
                *(
                    TenantResource(
                        tenant_id=tenant.id, provider="docker", resource_type="app", external_id=name, display_name=name,
                    )
                    for name in ("shop", "shop-pr-1", "orders", "try")
                ),
                PreviewEnv(
                    tenant_id=tenant.id, project="shop", branch="x", preview_project="shop-pr-1"
                ),
            ])
            await session.flush()
            here = await stacks_in(session, tenant.id, places["production"].id)
            there = await stacks_in(session, tenant.id, places["preview"].id)
            stranger = await stacks_in(session, "somebody-else", places["production"].id)
            return here, there, stranger

    assert asyncio.run(scenario()) == (["shop"], [], [])
