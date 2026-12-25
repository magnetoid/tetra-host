---
type: decision
status: accepted
tags:
- adr
links:
- 0019-team-project-environment-service-hierarchy-domains-are-account-level
created: '2026-12-25T00:00:00'
updated: '2026-12-25T00:00:00'
rules:
- id: tetra-account-and-team-words
  description: What a customer has is an account, and the people in it are a team. A person's own settings are "Your
    profile", never an account. "Tenant" is only a word of the code and never shown.
  severity: warn
- id: tetra-account-keeps-an-owner
  description: An account always keeps at least one active owner. Every way that changes a role or removes somebody
    goes through `TeamService`, which calls `one_at_a_time` before it counts them.
  severity: error
---

# ADR 0026: Accounts for platform admins, teams for their people

## Context
The owner wants what Plesk has: accounts with owners, and themselves as the super admin above them. The panel had teams
that sign up and wait for approval. A platform admin could approve and suspend them, but not see who owns one, make one,
or help when its only owner can't get in. Nobody could make a second owner.

## Decision
The `Tenant` of the code is shown as an account. Platform admin has a list of all accounts with their owners, and a page
for each: its people, its projects, and what it uses of its plan. They are read by `app/modules/platform_accounts`, a
part of the core, at `/api/v1/admin/accounts`, for platform admins only.

A platform admin makes an account by naming its owner, and gets a link to send them. Nobody but the owner ever knows a
password. The link is an invitation like any other: it works once, for 14 days, and only its hash is kept.

An owner can make other owners. The invitation that owners send still offers no owner: whoever joins is made one
afterwards, by name.

Making an account, links for its owners and changed roles are written both to the audit log and to that account's own
Activity. Its state and plan are still only in the audit log.

The panel's own account has platform staff and no owner: an owner there would see what every account has.

These endpoints aren't given to AI apps (ADR 0012).

## Consequences
A platform admin sees the names, addresses and states of an account's projects here, but can't open them. Opening an
account as its owner, with a reason and a proof, is step 3 of
`docs/superpowers/specs/2026-12-25-accounts-design.md`; choosing what each person can reach is step 2.
