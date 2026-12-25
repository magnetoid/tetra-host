"""Databases that an app brought along: which containers hold one, and how it is copied and put back.

The scripts run inside the database's own container and read its password from the container's
environment, so no password is ever in an argument. They copy all databases of the server, not
one: an app may use several.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

POSTGRES = "postgres"
MYSQL = "mysql"

LABELS = {POSTGRES: "Postgres", MYSQL: "MySQL"}

_IMAGES = {
    "postgres": POSTGRES, "postgresql": POSTGRES, "postgis": POSTGRES, "pgvector": POSTGRES,
    "timescaledb": POSTGRES, "timescaledb-ha": POSTGRES,
    "mysql": MYSQL, "mysql-server": MYSQL, "mariadb": MYSQL, "percona": MYSQL,
}
# Where they keep their data. It also gives away a database whose image is known only by number.
_DATA = {"/var/lib/postgresql": POSTGRES, "/bitnami/postgresql": POSTGRES,
         "/var/lib/mysql": MYSQL, "/bitnami/mysql": MYSQL, "/bitnami/mariadb": MYSQL}
_USERS = ("POSTGRES_USER", "POSTGRESQL_USERNAME")
_ONLY_A_NUMBER = re.compile(r"(sha256:)?[0-9a-f]{12,64}")

# Files that say a volume holds a database, whatever the image is called.
_TELLTALES = frozenset({"PG_VERSION", "ibdata1", "WiredTiger", "dump.rdb", "appendonlydir"})
MAY_NOT_RESTORE = "Copied as files, may not restore"


@dataclass(frozen=True, slots=True)
class AppDatabase:
    kind: str
    user: str
    dump_script: str
    restore_script: str
    # Ends well when the database takes connections. It asks over the network, because the images
    # first start one for themselves that can't be reached that way.
    ready_script: str


_POSTGRES_AS = (
    'set -e; export PGUSER="${POSTGRES_USER:-${POSTGRESQL_USERNAME:-postgres}}"; '
    'export PGPASSWORD="${POSTGRES_PASSWORD:-$POSTGRESQL_PASSWORD}"; '
)
# Roles first: databases belong to them. One that exists already isn't an error, anything else is.
_POSTGRES_DUMP = _POSTGRES_AS + r"""
roles=$(pg_dumpall -w --roles-only)
psql -w -X -A -t -d template1 -v ON_ERROR_STOP=1 -c "select format('DO \$tetra\$ BEGIN CREATE ROLE %I; EXCEPTION WHEN duplicate_object THEN NULL; END \$tetra\$;', rolname) from pg_roles where rolname !~ '^pg_' order by 1"
printf '%s\n' "$roles" | grep -v '^CREATE ROLE '
names=$(psql -w -X -A -t -d template1 -v ON_ERROR_STOP=1 -c "select datname from pg_database where not datistemplate and datallowconn order by 1")
printf '%s\n' "$names" | while IFS= read -r name; do
  [ -z "$name" ] || pg_dump -w --create --clean --if-exists -d "$name" </dev/null || exit 1
done
"""
# template1, because a database can't be dropped by somebody who is in it.
_POSTGRES_RESTORE = _POSTGRES_AS + r"""
psql -w -X -q -d template1 -v ON_ERROR_STOP=1 -c "select pg_terminate_backend(pid) from pg_stat_activity where pid <> pg_backend_pid() and datname is not null" </dev/null >/dev/null
exec psql -w -X -q -d template1 -v ON_ERROR_STOP=1 -f - >/dev/null
"""

_POSTGRES_READY = "exec pg_isready -q -h 127.0.0.1"

_MYSQL_AS = r"""set -e
file="${MYSQL_ROOT_PASSWORD_FILE:-$MARIADB_ROOT_PASSWORD_FILE}"
export MYSQL_PWD="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}"
if [ -z "$MYSQL_PWD" ] && [ -n "$file" ]; then MYSQL_PWD=$(cat "$file"); fi
"""
_MYSQL_READY = (
    'exec "$(command -v mariadb-admin || command -v mysqladmin)" ping --silent -h127.0.0.1 --protocol=tcp'
)
_MYSQL_DUMP = _MYSQL_AS + r"""
dump=$(command -v mariadb-dump || command -v mysqldump)
more=
if "$dump" --help 2>/dev/null | grep -q set-gtid-purged; then more=--set-gtid-purged=OFF; fi
exec "$dump" -uroot --all-databases --single-transaction --routines --triggers --events --flush-privileges $more
"""
# What was made since then goes too. The server's own databases can't be dropped, and needn't be.
_MYSQL_RESTORE = _MYSQL_AS + r"""
client=$(command -v mariadb || command -v mysql)
drops=$("$client" -uroot -N -B -e "select concat('DROP DATABASE ', char(96), replace(schema_name, char(96), concat(char(96), char(96))), char(96), ';') from information_schema.schemata where schema_name not in ('mysql', 'information_schema', 'performance_schema', 'sys')" </dev/null)
if [ -n "$drops" ]; then printf '%s\n' "$drops" | "$client" -uroot; fi
exec "$client" -uroot
"""


def data_folder(kind: str, mounts: Iterable[str]) -> str | None:
    """Of the places where a container has volumes, the one with the database's data."""
    for mount in sorted(mounts):
        for folder, holds in _DATA.items():
            if holds == kind and (mount == folder or mount.startswith(f"{folder}/")):
                return mount
    return None


def found_database(
    image: str, env: Mapping[str, str], mounts: Iterable[str]
) -> AppDatabase | None:
    mounts = list(mounts)
    name = image.split("@")[0].rsplit("/", 1)[-1].split(":")[0].lower()
    kind = _IMAGES.get(name)
    if kind is None and _ONLY_A_NUMBER.fullmatch(image):
        kind = next((k for k in (POSTGRES, MYSQL) if data_folder(k, mounts)), None)
    if kind == POSTGRES:
        user = next((env[key] for key in _USERS if env.get(key)), "postgres")
        return AppDatabase(POSTGRES, user, _POSTGRES_DUMP, _POSTGRES_RESTORE, _POSTGRES_READY)
    if kind == MYSQL:
        return AppDatabase(MYSQL, "root", _MYSQL_DUMP, _MYSQL_RESTORE, _MYSQL_READY)
    return None


def note_about(names: Iterable[str]) -> str:
    """A warning when the files at the top of a volume are those of a database."""
    return MAY_NOT_RESTORE if _TELLTALES & set(names) else ""
