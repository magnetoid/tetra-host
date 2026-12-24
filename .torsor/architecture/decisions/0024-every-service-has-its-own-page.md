---
type: decision
status: accepted
tags:
- adr
links:
- 0019-team-project-environment-service-hierarchy-domains-are-account-level
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2026-12-24T00:00:00'
updated: '2026-12-24T00:00:00'
rules:
- id: tetra-app-pages
  description: What is about one app goes on that app's page in the new console (`app_tabs`, `app_settings` or
    `app_cards` in a manifest), never on a project tab with a choice of app. What the services of a project share
    stays with the project.
  severity: warn
---

# ADR 0024: Every service has its own page

## Context
A project can hold several apps, but its page was about one of them. Deployments, logs, domains, variables and
settings showed the main app until another was picked, and each tab had a picker of its own. The owner asked for
several deployments in one project, laid out as in Coolify.

## Decision
A project opens with the list of its services. An app has its own page at `/projects/{project}/apps/{app}`, with
Overview, Deployments, Logs, Domains, Variables and Settings, as a database already had. The project keeps what its
services share: activity, analytics, DNS, mail, storage, security, the backup plan and its own settings.

Three places in the manifests make up the page: `app_tabs`, `app_settings` and `app_cards`. An item with
`for_git_apps` is left out for an app that isn't from Git. "+ New service" in a project offers the `new_items` that
have an `in_project` name.

The main app stays. It is what Visit site, the newest log lines and an address without an app are about.

## Consequences
Addresses from before lead to the right app (`src/lib/old-app-address.ts`). `/api/v1` kept its addresses and got one
more, `GET /console/projects/{slug}/apps/{app}`.

Changing a template's recipe and files, and Supabase as a template, are the next step of
`docs/superpowers/specs/2026-12-24-service-pages-design.md`.
