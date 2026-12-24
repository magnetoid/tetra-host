---
type: decision
status: accepted
tags:
- adr
links:
- 0007-platform-is-modular-and-plugin-based
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2026-12-23T00:00:00'
updated: '2026-12-24T00:00:00'
rules:
- id: tetra-backups-one-at-a-time
  description: Whatever touches a backup store (backup, copy, restore, tidying) holds `ones_turn()` from
    app/modules/backups/stores.py. Unlocking a store relies on nothing else using it.
  severity: warn
- id: tetra-backups-restore-goes-back
  description: A restore backs up the present state first and puts it back if anything fails. AI tools may list
    and start backups but never restore.
  severity: warn
---

# ADR 0023: Backups are encrypted by restic, here and off the server

## Context
Only managed databases had backups, on the disk they live on. The owner asked for backups on the server, for a quick restore, and off it, for a disaster.

## Decision
A `backups` plugin runs restic in a container. Each team has its own encrypted store with its own key, on the server and in one bucket at Backblaze B2. The panel's own store holds all of those keys and opens with a recovery key that only the owner has.

The key in the panel can't delete old versions in the bucket, and the bucket keeps them for 30 days. The panel asks Backblaze whether that is so, and calls the storage protected only then.

One thing runs at a time. A restore keeps the present state first and goes back to it when it fails or is cut off.

## Consequences
If the server and the recovery key are both lost, nobody can open the backups.

Managed databases, a weekly proof that a restore works and a tested way back from a lost server are later steps of `docs/superpowers/specs/2026-12-23-backups-design.md`.
