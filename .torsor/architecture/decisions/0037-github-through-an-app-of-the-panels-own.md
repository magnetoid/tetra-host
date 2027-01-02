---
type: decision
status: accepted
tags:
- adr
links:
- 0020-plugins-and-manifests
- 0031-a-deploy-key-per-team-and-repository
created: '2027-01-02T00:00:00'
updated: '2027-01-02T00:00:00'
rules:
- id: tetra-github-proof
  description: A team gets a GitHub repository only after somebody of it signed in at GitHub and GitHub said that they
    administer it (app/modules/github/connecting.py). Never believe an installation, a repository or an account that
    comes in an address or a request.
  severity: error
- id: tetra-github-no-person-token
  description: A person's token from GitHub serves one check and is given back. Nothing of a person's sign-in there is
    stored, logged or answered.
  severity: error
- id: tetra-code-hosts-seam
  description: The core knows no Git host's plugin. What a plugin knows about an app's code goes through
    app/services/code_hosts.py, and its screens through the places git_sources and git_settings.
  severity: warn
---

# ADR 0037: GitHub through an app of the panel's own

## Context
Connecting a repository took a deploy key and a webhook, both pasted by hand at GitHub. Most people stopped halfway, so
their apps weren't deployed on a push. The owner asked for one click, as a plugin. ADR 0031 had ruled out signing in with
GitHub, because a person's token opens all their repositories and stops when they leave.

## Decision
The panel registers a GitHub App of its own, once, with everything filled in by the panel. Teams install it on the
repositories they choose. It reads code with a token for one repository that lasts an hour, and GitHub reports every push
to one address.

Whose repository it is, is asked of GitHub with the sign-in of the person who connects, and only those that they
administer are taken. An installation covers a whole company and can be seen by every helper there, so its number proves
nothing. What is proven is kept by team (`github_repositories`), apart from which app uses it (`github_links`).

It is a plugin. The core asks `app/services/code_hosts.py` whether somebody knows a way into an app's code. Nobody does
when there is no link, and then the address, the deploy key and the app's own webhook count as before.

Left out: an OAuth app (opens everything of a person), and only explaining keys and webhooks better (still two things to
paste). Keys and webhooks stay for other hosts.

## Consequences
A platform admin has to set it up once, and the console and the panel need an https address on the internet.

Access that ends at GitHub ends in the panel at once, or within an hour if the message was lost. Sites go on. Access that
comes back is taken only when somebody connects again.

GitHub doesn't send a push again that the panel missed, so the panel compares at its start and every hour.

What the app may do is fixed when it is made. Asking for more later makes every account at GitHub agree again, so
"deployments" is asked for from the start, though step 2 uses it first.
