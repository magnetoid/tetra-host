# Refactoring the backend, the CLI and the MCP server

Roadmap phase 1 and architecture decision 2 (`docs/architecture/roadmap.md`): each plugin owns its API router, its
models, its CLI commands and its MCP tools.

## Rule

Nothing a person, the console, `tetra` or an AI app sees may change. What guards it:

- `tests/test_openapi_snapshot.py`: every address, its operation id, its input and its answers. It also refuses an
  endpoint that another one hides (splitting changes the order in which they are tried), and a published name that
  tells where in the code a type is.
- `tests/test_plugin_guards.py`: who may use each endpoint, and that a plugin that is off answers 404.
- The whole suite.

Names of five answer types in the OpenAPI document changed, because two modules used the same name. Nothing reads them.

## Steps

1. **The API per module (done).** `app/api/routes.py` (4,335 lines, 156 endpoints) and `app/api/contracts.py` (169
   types) are gone. Each module has `api.py` and `schemas.py`; what several share is in `app/api/answers.py`. Every
   plugin is written the same way, and the list of them is `app/modules/installed.py`, so that importing one module
   doesn't load all of them. `app/times.py` replaces 34 copies of two small functions.
2. **One place for errors.** About 130 blocks catch a service's error only to answer with its message. An app-wide
   handler does it instead. Two mistakes to put right there, each with a test: a provider's own error number used as
   the HTTP status, and an answer of a provider that can't be read passed on as a success.
3. **The CLI per area**, then **the MCP tools per area** (`tetra_cli/cli.py` has 4,525 lines). Guarded by a snapshot of
   every command and option.
4. **Work that is still in handlers goes into services**, then the largest services are split.

## Not part of it

These need a decision of their own: removing the old server-rendered pages, removing GraphQL (only tests use it), and
schema changes only through Alembic (roadmap phase 2, touches the live database).
