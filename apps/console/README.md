# Tetra console

The project-first hosting panel. Next.js, its own app in this repository, beside the current console in `apps/web`.

So far it runs on sample data only: invented projects kept in memory. Connecting it to the real backend is stage 2 of
[the design](../../docs/superpowers/specs/2026-12-15-project-first-console-design.md).

## Start it

From the repository's root:

```bash
pnpm install
TETRA_SAMPLE_DATA=1 pnpm console:dev
```

Then open http://localhost:3100. Restarting puts the sample data back. A build with `TETRA_SAMPLE_DATA=1` is refused, so
invented data can't reach a real server.

```bash
pnpm console:check                          # lint, types, unit tests
pnpm console:build
pnpm --dir apps/console exec playwright test   # the whole app, in your installed Chrome
```

## Plugins add everything

The panel has fixed places: the menu, the project's tabs, the cards on Overview, "+ New", project settings and team
settings. A plugin's manifest says what it adds to which place. The panel asks `/meta/capabilities` which items are on and
draws only those, so a plugin that is off leaves no trace.

To add something to a plugin:

1. Add an item to its manifest, with an id such as `uptime.alerts`. The part after the dot is the address. Until stage 2,
   manifests are in `src/sample/manifests.ts`.
2. Write the screen in `src/plugins/<plugin>/`.
3. Name it in `src/plugins/<plugin>/index.ts`, under the same place and id.

A new plugin also needs a line in `src/plugins/registry.ts`. Only `core`, `domains` and `usage` may add to the main menu.
A test fails when an item has no screen or a screen has no item.

## Imports

- Outside `src/plugins`, only `@/plugins/registry` may be imported from it.
- A plugin can't import another plugin. What two of them need goes to `src/components` or `src/lib`.
- Nothing here imports from `apps/web`.

The linter checks the first two. They keep every plugin removable.

## Data

Screens call `api()`: from `@/lib/api-server` on the server, from `@/lib/api-client` in the browser. Both have the same
paths, and only the server one knows where the answers come from.
