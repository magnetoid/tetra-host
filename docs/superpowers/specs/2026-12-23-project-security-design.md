# Security in each project

Status: approved on 2026-12-23. The list of what to put right is built; the rest comes in the order below.

## Why

The owner asked for a Security tab in the project, with advanced features. Competitors charge extra for much of it (single sign-on, password protection, audit log), and the self-hosted ones had many flaws between teams in 2026.

## What the panel has today

- Variables are encrypted, apps have limits for processor, memory and processes, databases sit on a private network per team.
- Second factor, single sign-on for a team, an activity log that names AI apps, keys that only read.
- Cloudflare's encryption, always HTTPS and DNSSEC per domain.

Missing: anything per project, and a place that says what is wrong. All public apps also share the router's network, so an app of one team can reach another team's app past the router.

## The tab

At the top, **what needs attention**, worst first. Each line says what is wrong, why it matters, and has the button that fixes it or opens the right screen. No score. Below it, four parts:

| Part | Basic | Advanced |
|---|---|---|
| Who can open it | Password for a service or for previews; previews stay out of search engines | Allowed and blocked addresses, team members only, a limit of requests per address |
| Protection of pages | Security headers with one switch, HTTPS always | Own Content-Security-Policy with a trial that only reports, block known bad paths (`/.env`, `/.git`), block AI crawlers |
| The app itself | No new privileges, unneeded rights removed | Read-only files, no way out to the internet, stronger isolation with gVisor where the server has it |
| What is inside it | Known holes in the image, checked after each deployment and every night | Stop a deployment with critical ones, secrets found in the code, list of components (SBOM) |

Every setting is per service, with the project's as the default. A change of access works at once, without a new version. What changes the app itself says that it takes a new version, and the health check protects it: if the app doesn't start with it, the old version stays.

## How

1. **Router rules.** Password, addresses, headers and blocked paths become labels for the router, on the app's address and on its own domains alike. One function writes them for both, so no address is left open. Passwords are stored as hashes only.
2. **A network per project** between the router and its apps, in place of the shared one. Existing apps move at their next deployment, or with a button. This closes the way between teams, and is first.
3. **Compose checks.** Before anything starts: no privileged mode, no host network, no Docker socket, no folders of the server. One place for templates, Git and imports.
4. **Image check** with Trivy, in a container of its own without the Docker socket, one at a time and with a memory limit. Its database needs about 1 GB of disk.
5. **Settings** in a table `security_settings` (team, project, service), by migration. All of it is a plugin, `security`, that can be switched off. Protection already set stays when the plugin is off.

## Approaches

1. **Our own layer at the router (chosen).** Works for every domain, wherever its DNS is.
2. Cloudflare's firewall. Stronger against large attacks, but only for domains there, and it costs extra per domain. Later as an option beside ours.
3. A full firewall such as CrowdSec or Coraza now. Many false alarms, and it needs care every day. After the parts above.

## Who may do what

Owners and admins change, members look. A password is shown once. Every change is in Activity. Another team's project answers 404. AI apps may read what needs attention, and change nothing here.

## Order

1. Network per project and Compose checks.
2. The tab with what needs attention, password, addresses, private previews.
3. Headers, blocked paths, limit of requests.
4. Image check and secrets in code.
5. Rights of the app, read-only files, gVisor.

Each step has `tetra project security SLUG` and the same for AI apps to read, and lands on its own.

## Done when

- A test with two teams shows that an app can't reach another team's app, on GitHub's real Docker.
- A protected service asks for the password on every one of its addresses.
- A template with the Docker socket or a privileged service is refused with a plain reason.
- A setting that would break the app leaves the old version running.
