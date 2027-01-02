# Tetra console

The project-first hosting panel. Next.js, its own app in this repository.

It runs on sample data, which is invented and kept in memory, or against a real backend.
[The design](../../docs/superpowers/specs/2026-12-15-project-first-console-design.md) says why it is built around projects.

## Start it

From the repository's root:

```bash
pnpm install
TETRA_SAMPLE_DATA=1 pnpm console:dev
```

Then open http://localhost:3100. Restarting puts the sample data back. A build with `TETRA_SAMPLE_DATA=1` is refused, so
invented data can't reach a real server.

```bash
pnpm console:check                     # lint, types, unit tests
pnpm console:build
pnpm --dir apps/console test:e2e       # the whole app on sample data, in your installed Chrome
pnpm --dir apps/console test:real      # the same with the real backend
```

`test:real` builds the console, then starts it and a backend of its own with an empty database, so it needs the Python packages in `.venv` in the
repository's root, or an interpreter that has them in `TETRA_PYTHON`. Git is real there, with repositories made during the
test. Docker is replaced by `e2e-real/fake-docker.py`, which runs nothing.

### With a real backend

Start the backend with an admin to sign in with, then the console:

```bash
ADMIN_BOOTSTRAP_EMAIL=you@example.com ADMIN_BOOTSTRAP_PASSWORD=<a password> .venv/bin/uvicorn app.main:app --port 8088
pnpm console:dev
```

Set `BACKEND_API_BASE_URL` when the backend isn't at `http://127.0.0.1:8088/api/v1`. The browser never talks to it: the
console's server keeps the session in a cookie that scripts can't read, and passes requests on.

## Look

The building blocks follow [shadcn/ui](https://ui.shadcn.com), cut down to what the console uses and in its own colours:
`src/components/ui` has among others `Button`, `Badge` (a state in a word or two), `Avatar`, `Tooltip`, `Skeleton`,
`Card` (a part of a page), `Empty` (a page with nothing yet, and the first thing to do) and `Table`.

Charts use shadcn/ui's `chart` (`src/components/ui/chart.tsx`, with Recharts). Load one with `next/dynamic` from a client
component, as `src/plugins/analytics/chart-card.tsx` does, so that other pages stay light, and put its numbers in a table for
screen readers.

- `src/app/(console)/@path` makes the path on top of every page (`Path`), from its address. Its arrows lead to other projects, services and domains.
- `ShellFrame` draws what is around every page: the menu, which a person can narrow to its icons (the button on top, or
  Cmd/Ctrl+B; a cookie remembers it), and the account in the top right corner.
- A plugin that adds an item to the menu names its icon, from `lucide-react`, in `icons` in its `index.ts`.
- A tooltip only repeats what is said elsewhere, because a phone doesn't show it.
- A `Table` without room for its columns turns each row into a small block, so nothing needs scrolling sideways.

### Forms, windows and notices

A control stands in a `Field`, which gives it its name, help and problem, for screen readers too:

```tsx
<form noValidate onSubmit={save} className="grid max-w-[560px] gap-[18px]">
  <Field label="Name" optional help="Shown to your team."><Input value={name} onChange={…} /></Field>
  <Field label="Size in GB"><InputGroup end="GB"><Input type="number" … /></InputGroup></Field>
  <Checkbox label="Read only" about="It can't change anything." checked={…} onChange={…} />
  <Problem>{problem}</Problem>
  <div><Button type="submit" variant="primary" disabled={busy}>Save</Button></div>
</form>
```

One `Field` holds one control; a second one in it needs an `aria-label`. `RadioGroup` is for a few choices that are all in
sight, `SwitchField` for what counts at once or belongs to a setting, `Dialog` and `ConfirmDialog` for windows, `Alert` for a
notice on the page, and `Problem` for what went wrong with what somebody just did. `src/components/ui/made-of-ours.test.ts`
fails when a screen makes one of these by hand.

## Motion

Everything that moves follows a few rules, so that it stays quick and nobody is left out:

- How long and how it lands are tokens in `src/app/globals.css` (`--motion-fast`, `--motion`, `--motion-slow`, `--ease`).
  `transition-*` utilities take them by themselves.
- Only `opacity` and `transform` move, so nothing pushes its neighbours around.
- People who ask their system for less motion get none. CSS follows the rule at the end of `globals.css`; what a script
  moves asks `motionOff()` or goes through `play()` in `src/lib/motion.ts`.
- Use what is there: `rows-arrive` on a list, `Skeleton` and `Loading` for what is on its way, `fade-in-out` and
  `pop-in-out` on dialogs and menus, `StatusDot busy`, `CountUp`, `Arrive` (already in `Page` and `Sections`) and
  `SlideMark` in a menu.
- The browser tests run with reduced motion, so nothing is still moving when they look. `e2e/motion.spec.ts` turns it
  back on and checks both.

## Addresses

Every app has its own page, `/projects/{project}/apps/{app}`. Addresses from when a project's tabs were about one app
lead there through `src/lib/old-app-address.ts`. Make links with `appLink` and `projectLink` from `src/lib/project-link.ts`.

Addresses that moved, and those of the dashboard from before this console, lead to their new place through
`src/lib/moved.ts`, because people have bookmarks.
Registering, invitations (`/auth/accept-invite`), single sign-on (`/auth/sso/...`), `/docs` and `/status` have the same
addresses as before, because they are in e-mails and at identity providers. So must `/auth/reset` stay: the panel's
email leads there, with what it carries after a `#`. `/auth/forgot` asks for such a link, and the sign-in page offers it
only when `GET /auth/ways` says that the panel can send one.

Platform admin (overview, accounts, admins, plans, AI credits, backups, email, the audit log and plugins) is at `/admin`,
with its own menu in place of the main one. A section may have pages of its own under it, as `/admin/accounts/[slug]` has:
`AdminPage` hands the rest of the address to the section's screen as `rest`.

## Plugins add everything

The panel has fixed places: the menu, the project's tabs, the cards on Overview, what services use (`use_cards`, on
the project's Overview and on the app's), an app's tabs, settings and cards, a domain's tabs, "+ New", project settings
and team settings. What is about one app goes on that app's page, not on a project tab with a choice of app (ADR 0024).
The Visitors and log cards on Overview are about the main app, so they say its name when there are more. A plugin's manifest says what it adds to which place. The panel asks `/meta/capabilities` which items are on and
draws only those, so a plugin that is off leaves no trace.

To add something to a plugin:

1. Add an item to its manifest, with an id such as `uptime.alerts`. The part after the dot is the address. Manifests
   are in the backend, `app/modules/<plugin>/plugin.py`. Then run `UPDATE_SNAPSHOTS=1 .venv/bin/pytest
   tests/test_plugin_manifests.py`, which writes them to `src/sample/manifests.json` for the sample and the tests.
2. Write the screen in `src/plugins/<plugin>/`.
3. Name it in `src/plugins/<plugin>/index.ts`, under the same place and id.

A page whose content changes by itself uses `StaysCurrent` (or `useStaysCurrent`), so that nobody has to reload it.
Forms and settings don't.

A new plugin also needs a line in `src/plugins/registry.ts`. Only `core`, `domains` and `usage` may add to the main menu.
A test fails when an item has no screen. At runtime such an item is left out and reported in the log.

`src/plugins/previews/` holds screens of what is planned, with invented examples, so that they can be looked at before
anything is built behind them. They read nothing and save nothing. The plugin starts switched off (`starts_off` in its
manifest), and only platform admins see it. When one of them gets its backend, it moves to a plugin of its own.

### How a service is, and its buttons

The backend decides how a service is, and sends its `state`, what it is `busy` with and its `problems`.
`src/components/project/service-state.ts` turns them into a dot and words, for the list, the map, Projects and the
service's own page. A screen never works that out by itself.

`service-actions.ts`, beside it, says which buttons a service has, for whom and when they are off. `ServiceMenu` is that
menu in a list, and `ServiceActions` the menu and one button on the service's page. After a new state or button, change
`src/sample/backend.ts` too, and add the state to `WAYS` in `src/sample/hard-case.ts`, where the browser tests see them all.

### Services on Overview

A plugin whose things belong to a project, such as mail domains or buckets, names a source for them under
`overview_services`: where they are read, one row for each, and what to say when there are none. The list and the map
show the same rows; `onMap` says whether each is a card too.

### Numbers on Projects

A plugin that counts something for each project names a source under `project_numbers`: where it is read, and what it
says. Each is a column of the list, up to two totals above it, and a way to sort. They arrive after the list. A project
the plugin knows nothing about has no row, which shows as a dash. 0 is shown as 0.

### The map

`src/plugins/core/map-screen.tsx` puts the cards together on the server, `map-canvas.tsx` draws them in the browser, and
`map-arrange.ts` places those that nobody has moved (ADR 0025). The pages of a service open beside it: `ServicePanel`
finds the same screens that the app's own page shows. So a screen links to the real pages with `appLink`, and the panel
leads those clicks back to itself through `src/lib/panel-address.ts`. In a panel `wide:` doesn't apply, so a screen is
laid out there as on a phone.

## Imports

- Outside `src/plugins`, only `@/plugins/registry` may be imported from it.
- A plugin can't import another plugin. What two of them need goes to `src/components` or `src/lib`.

The linter checks both. They keep every plugin removable.

## Data

Screens call `api()`: from `@/lib/api-server` on the server, from `@/lib/api-client` in the browser. Both have the same
paths, and only the server one knows where the answers come from. `src/contract` has their shapes. The backend's side is
`app/modules/console`, and `src/sample/backend.ts` answers the same requests from memory, so a change goes to both.
