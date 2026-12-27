---
type: decision
status: accepted
tags:
- adr
links: []
created: '2026-12-27T00:00:00'
updated: '2026-12-27T00:00:00'
rules:
- id: tetra-one-console
  description: apps/console is the only web console. What people see and do in a browser goes there, as a plugin's
    screen; don't start a second one beside it.
  severity: error
---

# ADR 0033: One console

## Context
The project-first console took over the console's address in December 2026. The dashboard from before it (`apps/web`)
stayed under `/classic` as a way back: a second app to build, test, deploy and keep in step, that nothing linked to
except one line in the menu. Every screen people used had moved.

## Decision
The old dashboard is removed: its code, its service, `/classic` and the way back to it. What stays:

- **Old addresses.** `src/lib/moved.ts` leads them to their new place, because people have bookmarks.
- **The API.** Every endpoint the old dashboard used is also used by the console, `tetra` or AI apps.
- **The templates' logos**, which moved to `apps/console/public`.

Gone with it, on purpose: the AI playground. `tetra ai chat` does the same.

The decisions about how the old dashboard was built (ADR 0002, 0006, 0008 and 0010) went with it. The console follows
shadcn/ui too, and draws its few charts itself; its README says how.

## Consequences
- The first deploy cleans the server, once the new console answers.
- `deploy.sh --rollback-console` goes back one build of the console, not to another dashboard.
