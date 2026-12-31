# Contributing to Tetra Host

## Setup

Follow the "Run it locally" section of the [README](README.md) — backend venv + `pip install
-e ".[dev]"`, console `pnpm install`. No provider credentials are needed for development or
tests.

## Before you open a PR

Run the same checks CI runs:

```bash
ruff check .        # backend lint (line length 100)
pytest              # backend tests
pnpm console:check  # console lint + typecheck + vitest
```

CI runs the backend tests on PostgreSQL too. To do the same, name a server where the user may create databases, and a
database whose name begins with `test_` (it is dropped and made again for every test):

```bash
DATABASE_URL=postgresql://me@localhost/test_panel pytest
```

## Ground rules

- **Thin handlers, fat services.** Route handlers stay thin; provider and domain logic lives in
  `app/modules/*/service.py` / `app/services/*`. Provider HTTP goes through
  `app/services/http.py` (`request_json`) and raises `ProviderAPIError`. `app/api/errors.py` turns it,
  and every `Refused` of a service, into an answer.
- **Features are plugins.** New capability = new module under `app/modules/<name>/` added to
  `INSTALLED` in `app/modules/installed.py` — don't grow `app/main.py` or bolt routes onto unrelated modules.
- **Parity is a charter rule.** A dashboard feature ships with the matching `tetra` CLI command
  (and, where safe, MCP exposure). The console, CLI, and MCP all consume the same `/api/v1`
  contract, typed in each module's `api.py` and `schemas.py`.
- **Multi-tenancy is mandatory.** Data access, API responses, and admin behavior isolate by
  tenant; platform-global shortcuts are debt.
- **Console conventions.** Screens belong to plugins (`src/plugins/<plugin>/`) and call `api()`
  from `lib/api-server.ts` or `lib/api-client.ts`; primitives live in `components/ui/*`; the
  sample in `src/sample/backend.ts` answers what the backend does. See
  [apps/console/README.md](apps/console/README.md). This Next.js version has breaking changes
  vs. tutorials — check `node_modules/next/dist/docs/` first.
- **Tests ride along.** Behavioral changes come with pytest coverage (backend) or vitest
  component tests (console). CSRF-protected form flows have a helper:
  `extract_csrf_token(html)` in `tests/conftest.py`.
- **Keep intent docs true.** If you change architecture, update `.torsor/` (and `CLAUDE.md`
  where relevant) in the same PR.
