# Numbers and graphs on Projects

Status: proposal of 31 December 2026, waits for the owner.

## Why

Projects says what is live and what changed. Who visits, and which project fills the server, is on two other pages. The
owner wants to see that on the list itself.

**It works when** one look at Projects says which project is busiest, which uses most memory, and whether either changed
this week.

## What people see

- **Four numbers above the list,** for all projects together, each with its line over the period: visitors, requests,
  memory, disk. A click opens Analytics or Usage.
- **Two more things in every row:** visitors with a small line, and memory with the processor under it. The band of
  versions and the last change stay as they are.
- **24 hours, 7 days, 30 days** for all of them, and **sort** by name, visitors or memory. Both are in the address.
- What isn't known is a dash, never 0: an app that isn't counted or measured yet.
- On a phone the four numbers are two by two, and a row says its numbers in one line of text, without graphs.

## Approaches

| | For | Against |
|---|---|---|
| **Plugins add numbers to Projects** (chosen) | Analytics and Usage bring their own and take them along when switched off. The core knows neither | A new place in the manifests |
| The core reads both | Less to write | Breaks the rule that the core knows no plugin |
| A dashboard page of its own | Room for more | One more page. The owner asked for the list |

## How

- A new place `project_numbers` in the manifests. Analytics adds visitors and requests, Usage adds memory with processor,
  and disk. The numbers come from `/console/analytics` and `/console/usage`, which have them by project already; the
  first also gets the requests of each day. Nothing new is measured and no database change is needed.
- The list shows at once, and the numbers arrive after it. When they can't be read, the list stays and says so.
- The lines are `Sparkline`, which is there. Every graph also has its numbers as text for a screen reader.
- `tetra analytics` and `tetra usage` tell the same already, and so do the AI tools.

## Not here

"Needs attention" and the state of backups on Projects belong to the package of 29 December. Pictures of sites have
their own design.

## Checks

One or both plugins off; a team with no project, one and fifty; an app never counted; light, dark, phone, keyboard;
another team's numbers never in a sum.
