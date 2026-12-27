---
type: decision
status: accepted
tags:
- adr
links: []
created: '2026-12-27T00:00:00'
updated: '2026-12-27T00:00:00'
rules:
- id: tetra-git-key-one-call
  description: A private key for Git reaches git only through `ssh_for` (app/services/git_ssh.py), as a file for one
    call. Never put one in a home folder, an agent, a variable, an argument, a log, an answer or the audit log.
  severity: error
- id: tetra-public-addresses-only
  description: Before the panel connects to a host that a person typed, look it up with `public_address`
    (app/services/public_address.py) and connect to the address it gives, not to the name again.
  severity: error
---

# ADR 0031: A deploy key per team and repository

## Context
Only the platform's own team could deploy private repositories, with one GitHub token for the whole panel. A customer
couldn't bring their own code. The panel works for many teams on one server, so whatever opens a customer's code must
open nothing else, and must not be usable by another team.

## Decision
The panel makes an Ed25519 key for one team and one repository. The person pastes the public half at the Git host as a
deploy key that only reads. Left out:

- **A key per app.** Two apps from one repository would need two keys, and GitHub refuses the same key twice.
- **A token or a sign-in with GitHub.** It opens more than one repository, belongs to a person who may leave, and works
  at one host only.

A new key waits until a check passes with it, so a deploy never breaks while somebody pastes it. Git gets the key as a
file for one call, with none of ssh's own settings.

The three big hosts must show the identity that comes with the panel. Any other is trusted at the first check and must
stay the same; an owner accepts a change by its fingerprint, and a new deploy key never does.

Git connects to the address that the panel looked up and found public, not to the name, which could lead into the
server's own network a moment later. This holds with and without a key, over ssh and over https. There git may not
follow a host that sends it on either, also not the big ones: a project at gitlab.com can have a link to anywhere. The
panel asks where to, checks that place like an address that somebody typed, and lets git read from there.

On any other host a repository is its address with the user and the way the path is counted, as with plain ssh two users
have two homes. On the three big ones all ways to write it are the same.

## Consequences
- Works with any Git host that speaks SSH and is on the internet. One that is only reachable inside doesn't.
- When GitHub, GitLab or Bitbucket changes its identity, the panel needs an update before it reads from there again.
- A web address of an unknown host says nothing about its SSH address, so people type that one.
