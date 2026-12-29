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

Names of six answer types in the OpenAPI document changed, because two modules used the same name. Nothing reads them.

## Steps

1. **The API per module (done).** `app/api/routes.py` (4,335 lines, 156 endpoints) and `app/api/contracts.py` (169
   types) are gone. Each module has `api.py` and `schemas.py`; what several share is in `app/api/answers.py`. Every
   plugin is written the same way, and the list of them is `app/modules/installed.py`, so that importing one module
   doesn't load all of them. `app/times.py` replaces 34 copies of two small functions.
2. **One place for errors (done).** Services raise `Refused` (`app/services/refusals.py`) with a text for the person
   and a status; `app/api/errors.py` turns it, and the errors of the engine, of providers, of the plan and of plugins
   that are off, into the answer. About 160 blocks that only did this are gone. `mail/backups_api.py` keeps its own
   translation on purpose. Two mistakes were put right, each with a test (`tests/test_error_answers.py`): a provider's
   own error number was used as the HTTP status, and an answer of a provider that can't be read was passed on as a
   success.
3. **The CLI per area, then the MCP tools per area (done).** `tetra_cli/cli.py` went from 4,525 lines to 67:
   `tetra_cli/commands/` has a file for each area, `panel.py` how the panel is reached and `output.py` how answers are
   printed. `tetra_cli/tools/` has the tools for AI apps. Every command, option, tool and argument was compared with
   those from before and is the same; only the order in `tetra --help` and in the list of tools changed.
4. **Work that was still in handlers is in services, and services that did several things are split (done).**
   - `deploys/service.py` (1,849 lines) is what can be asked for. `work.py` is what a deployment does in the
     background, `taking_over.py` how a new version replaces the one that runs, `running.py` which ones run now,
     `records.py` what the database knows of them, and `variables.py`, `hooks.py`, `old_images.py`, `version.py`,
     `log_stream.py` and `tools.py` the smaller parts.
   - `console/app_page.py` is the page of one app, `mail/domain_records.py` the DNS records of a mail domain.
   - `docker_engine.py`, `backups/runner.py` and `importers/service.py` stay as they are: long, but each about one
     thing, with short methods.

## What did change

Endpoints that caught nothing before were answered by an app-wide net: status 502 and a text that began with the
provider's name. They answer now like all the others: with the provider's own status when it refused the request
(4xx), and without its name in front.

## Not part of it

These need a decision of their own: removing the old server-rendered pages, removing GraphQL (only tests use it), and
schema changes only through Alembic (roadmap phase 2, touches the live database).
