# Usage page: design

Status: approved by the owner on 2026-12-26.

## What and why

Usage showed what every app is *given* (its share of the plan), added up. The numbers never moved, whatever the apps
did. The page now shows what they really use, by project and service, with the plan below it.

**Goals:** see which project and service uses the most memory, processor, disk and traffic, and how that changed; the
same numbers for a platform admin on the page of each account, in the CLI and for AI apps.

**Not in this version:** charging by use, warnings, and stopping apps over a limit.

**It has failed if** a team sees another's numbers, something that isn't known is shown as 0, or measuring makes the
panel slow for others.

## Approaches

| | Trade-off |
|---|---|
| Ask Docker while the page opens | Quick to build, but nobody sees what used the memory yesterday |
| **Measure every 5 minutes and keep sums (chosen)** | History, one question to Docker for the whole server, no new service |
| Prometheus and cAdvisor | Finer numbers, and one more thing to run, secure and update |

## Measuring

- **Memory and processor** every 5 minutes: one `docker stats` for all containers, added up by stack. Only stacks that
  belong to a team are kept.
- **Disk** once a day after 04:00 UTC: the volumes of each stack, one stack at a time, in a small container that can
  only read them. Images and folders of the server aren't in it, and the page says so.
- **Traffic** is what the router's log says, which Analytics counts already. **AI** is what the team was charged.
- It runs beside the scheduler and holds no database transaction while it waits for Docker.
- Tables `usage_hours` (kept 90 days) and `usage_days` (kept a year, with the disk): for each stack the sum and number
  of measurements and the most memory. A row `*` holds the team's total, since its peak isn't the sum of its apps'
  peaks. It counts every round, so that a time without measuring is a gap and not 0, and an app that stood still
  half the time counts half.
- With the Usage plugin off for a team, nothing is kept about it.

## What it shows

`GET /api/v1/console/usage?period=24h|7d|30d`, and `GET /api/v1/admin/usage/{slug}` for platform admins.

- Five numbers with a small chart each: memory and processor on average (and the most memory), disk now, traffic and
  AI added up. 24 hours by hour, the rest by day, in UTC.
- By project, those with the most memory first; each opens to its services with their environment. What was removed
  since is one line of its own.
- What isn't known has a dash or a sentence, never 0. This also puts right that mailboxes showed 0 when the mail server
  didn't answer.
- "Your plan" keeps the limits as they were, apart from the use.
- `tetra usage [--period] [--account SLUG]`, and the tool `measured_usage` for AI apps.

## Tasks

1. Tables, migration `0025_usage`, `app/modules/billing/measuring.py`, and what it asks of `DockerEngine`.
2. `app/modules/billing/measured.py` and the two endpoints; mailboxes unknown instead of 0.
3. The page: `components/usage/`, `plugins/usage/usage-page.tsx`, the sample backend.
4. The same part on an account's page.
5. CLI and AI tool, `docs/OPERATIONS.md`.
6. All tests, a look in the browser on a computer's and a phone's width, light and dark, and an independent review.
