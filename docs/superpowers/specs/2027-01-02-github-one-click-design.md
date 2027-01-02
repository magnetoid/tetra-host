# Connect GitHub with one click

Status: approved by the owner on 2 January 2027.

## Why

Today a person connects a repository by hand, twice. For a private one they paste a deploy key at GitHub. For deploys
on push they paste a webhook's address and its secret. Most people stop there, so their apps aren't deployed on push.

Success is: someone presses **Connect GitHub**, picks a repository from a list, and from then on every push is live.
They copy nothing.

## What people get

**Once, by a platform admin.** Platform admin, GitHub, has one button: "Set up GitHub". GitHub opens with everything
filled in, the admin presses "Create", and is back in the panel. That registers the panel with GitHub as an app.

**Once, by each team.** An owner or admin presses "Connect GitHub" in New or in the team's settings. GitHub asks which
repositories the panel may read. They choose and are back.

**For each app.**

```
App from Git

[ GitHub ]  [ Another address ]

  acme/shop          private   pushed 2 hours ago   [ Deploy ]
  acme/docs                    pushed yesterday     [ Deploy ]
  A repository is missing? Choose more on GitHub

Branch          main
Deploy on each push             on
Preview of each other branch    off
```

**Apps that are there already** get a button in their Git settings: "Use the GitHub connection". Their own webhook is
switched off in the same moment, so that a push isn't deployed twice, and the page says which one to delete on GitHub.

**GitHub shows it too.** At each commit GitHub says whether it is being deployed, is live or failed, with a link to the
log and to the site. This is the second step.

## How signing in works

| Who | Shows what | For how long |
|---|---|---|
| The panel, to GitHub | A key that GitHub gave it at the setup. It is kept encrypted | Until it is replaced |
| A person, when they connect | They sign in at GitHub, never in the panel | The panel uses it for one check and throws it away |
| A deploy | A token for that one repository that can only read | One hour |
| GitHub, on a push | A signature that the panel checks | Each message |

No person's token is kept. So nothing stops when somebody leaves, which is why ADR 0031 ruled out signing in with GitHub.

## It is a plugin

The owner decided on 2 January 2027 that GitHub is a plugin of its own. It adds its tab to "App from Git", its part to an
app's Git settings, its page in the team's settings and its section in Platform admin. The core knows nothing of it:
it only offers the places, and asks whoever is there for access to a repository.

Switched off, for everybody or for one team, nothing of it is shown, pushes aren't deployed, and GitHub gets no news. Apps go
on running and the connection is kept, so switching it on again needs no new setup. An app whose private repository was read
through it says at the next deployment that the GitHub plugin is off. Deploy keys, own webhooks and "Another address"
belong to the core and work without it.

## Approaches

| | Good | Bad |
|---|---|---|
| **A. GitHub App** (picked) | One click, chosen repositories only, tokens of an hour, one webhook for everything | A platform admin sets it up once |
| B. Sign-in with a GitHub OAuth app | Simpler to build | Opens all repositories of a person, and stops when they leave |
| C. Keep keys and webhooks, explain them better | Nothing new | Still two things to paste |

C stays as it is for GitLab, Bitbucket and own Git servers.

## Rules

- **A team gets only repositories that the person who connects administers.** GitHub also lists repositories where
  somebody is a mere helper, and an app may already be there for a whole company. Without this rule a helper could take
  the company's code into a team of their own. The panel keeps the list of repositories that were proven, and asks again
  when more are added.
- The number of the installation that comes back in the address is never believed. GitHub warns that it can be made up.
  The panel asks GitHub with the person's own sign-in.
- Going there and back is tied to the person, the team and the browser session, works once, and for ten minutes.
- A push deploys only if its signature, installation, repository and branch all match. One that comes twice deploys once.
- GitHub doesn't send a push again when the panel was down. At its start the panel compares the last commit of each
  connected app with what is live, and deploys what was missed.
- A repository that was taken away on GitHub, or an app that was removed there: the site goes on, the Git page says what
  happened and has the button to connect again.
- Code from forks is never built. Only branches of the repository itself get a preview, and previews are off at first.
- Connecting, disconnecting and the setup are in the audit log. Keys and tokens never are.

## Steps

1. Setup, connecting, the list of repositories, deploying on push, moving existing apps over. Console, `tetra github
   show|disconnect`, and for AI apps reading only. Migration for the setup, the connections and the repositories.
2. Deployments and their state shown on GitHub.

Each step has its own pull request. Nothing changes for apps that don't use it.

## Not in this design

One-click connections to GitLab and Bitbucket, GitHub's own servers for companies, several apps from folders of one
repository, and a build for each pull request from a fork.
