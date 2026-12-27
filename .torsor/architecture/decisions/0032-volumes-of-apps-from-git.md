---
type: decision
status: accepted
tags:
- adr
links: []
created: '2026-12-27T00:00:00'
updated: '2026-12-27T00:00:00'
rules:
- id: tetra-volume-filled-once
  description: Only `VolumeFilling` (app/services/volume_filling.py) puts files into an app's volume at a deploy, and
    never clears one that a version has had (`app_volumes.used`) or that has no container to copy from again. It may
    hold the only copy.
  severity: error
- id: tetra-volume-owner-by-label
  description: Whose a Docker volume is says its Compose label, never its name. Before a volume is mounted, filled,
    shown or deleted for an app, look at the label (`owners_of`).
  severity: error
---

# ADR 0032: Volumes of apps from Git

## Context
Each deploy of an app from Git starts a new container, and what the old one had written was gone. Customers with
uploads or a SQLite file couldn't use the panel, or lost data without a warning. Backups and Kept data already know
Docker volumes by their stack.

## Decision
A team names the folders to keep. The panel mounts a Docker volume for each, and at its first deploy copies what the
app has there now, while the app is stopped. Left out:

- **A volume plugin or a file system over the network** (JuiceFS, Longhorn). The panel has one server; they need a
  database or Kubernetes of their own. One can come as a plugin when there are more servers.
- **Folders of the server.** They have no owner, so nothing could tell whose they are, and a path would open the server.
- **Letting Docker fill the volume.** It takes the image's files, not those the app has written, and gives the folder
  back to root.
- **Keeping every folder by itself.** The panel can't tell uploads from a cache.

The panel looks at the container that is there, not at a note, to decide whether files must come along: a note could be
wrong after a deploy that was cut off. A volume counts as used from the moment a container has it. Two notes only make
it more careful: `used` forbids clearing, and `copying` says that the volume holds part of a copy, so the next deploy
copies again as long as the old container has the files.

The version before is put back when the new one passes beside it and then dies on the real files.

## Consequences
- The first deploy with a new volume stops the app for as long as the copying takes. Later ones don't.
- Going back restores the version, not the files that the failed one changed.
- Two versions never write to the same volume, so an app with volumes is offline for the moment of the swap, as others.
