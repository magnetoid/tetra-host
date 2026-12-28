# Coolify → Tetra: PostgreSQL/Supabase trial only

A trial is not a migration. The importer refuses PostgreSQL cutover at both the API
claim and the worker, even if the trial passed or a legacy run is retried. An HTTP
probe cannot prove database integrity, restore freshness, writer fencing or data parity.
Do not bypass the guard. A separate cutover design must fence **all** source writers,
prove that the destination includes the final source writes, verify data and routing,
and define how to handle writes after switching or rolling back.

## On an approved, isolated test host

1. Create a fresh plan. For each PostgreSQL volume, record `volumes[].source` and
   `volumes[].stage_restore` together with the tenant ID and run ID. The plan checks
   the live Docker volume's existence but does not read the PostgreSQL data volume
   to measure its size. It rejects multiple Compose keys resolving to the same
   live PostgreSQL volume before any volume helper runs. Use a new plan if the Kong container changes image or if
   the plan predates this feature. Kong in a PostgreSQL stack must have exactly one
   running container for its Compose project/service; the plan uses its locally
   verified full image ID, with `pull_policy: never`, even if the source tag is absent.
2. A trusted Docker operator creates the exact planned restore volume with the
   default local driver (no bind/NFS/driver options) and labels:
   - `tetra.import.tenant=<tenant ID>`
   - `tetra.import.run=<run ID>`
   - `tetra.import.source=<exact source volume name>`
   - `tetra.import.kind=verified-postgres-restore`

   Treat those labels as an operator attestation, not proof of backup provenance.
   Populate that separate volume from an approved consistent PostgreSQL backup
   (for example, restore a logical backup into a fresh, compatible cluster).
   **Never** populate it by copying active PGDATA. Verify startup, recovery,
   PostgreSQL major version, Supabase roles/extensions, and representative data
   against expected results on the isolated system. Stop PostgreSQL cleanly, remove
   its temporary container, and leave the restore detached and unchanged. The
   mount must be PGDATA itself, with no external tablespaces/WAL or symlinks.
3. Before running the trial, audit the frozen Compose, environments, config binds,
   services and network policy: use only isolated endpoints, keep outbound side
   effects disabled, and make sure ports are not exposed to untrusted clients.
   The importer does not rewrite arbitrary DSNs or sandbox user services. Do not
   stage on a host where the trial could reach production services or data.
4. Stage copies the verified restore read-only into a fresh trial destination. It
   rejects wrong/missing binding, non-local or aliased restore drivers, any attached
   container, missing PGDATA files, a postmaster PID file, symlinks, and existing
   destination volumes. Never remount, replace or mutate the restore while staging;
   the Docker operator is trusted and checks are not a lock against concurrent
   Docker administrators. On retry, explicitly remove only the old trial stack and
   its verified trial destinations, not the live or input restore volumes.

## Limits and tests

Supported PostgreSQL shape: one named data volume per recognized DB service, rooted
at PGDATA, plus optional read-only app-local initialization binds. Known PostgreSQL
images, conventional data paths, and explicit absolute `PGDATA` are recognized;
unsupported layouts fail rather than switching to a raw copy. A `PG_VERSION` check
also blocks ordinary copy helpers from copying a discovered cluster, but cannot
classify arbitrary custom images, remote databases, external mounts or custom
storage layouts. This is not a general migration or backup verifier.

Regression suite: `tests/test_importer_safe_supabase.py`,
`tests/test_importer_compose.py`, `tests/test_importer_routed.py`, and
`tests/test_importer_service.py`. Use an isolated worktree with no `.env`, a scrubbed
environment, and the default test SQLite fixture. Tests fake the Docker runner to
verify generated Compose and commands, and run the PGDATA shell check against
fixture files. They do not perform a real Docker deployment or PostgreSQL restore.
