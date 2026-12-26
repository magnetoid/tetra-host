# Accounts, their owners and their users

Status: approved by the owner on 25 December 2026. Not built yet.

## Why

The owner knows this from Plesk: they are the super admin, below them are the owners of accounts, and below those the users of each account. The panel has the same people but not the same control. A platform admin sees a list of team names, without who owns them, who is in them or what they use. And everybody in a team sees the whole team: a developer hired for one site sees all of them, and somebody who only looks after mailboxes can't be given just that.

It also comes before the move away from Plesk, because each site that moves needs an account and an owner to go to.

## Goals

- The super admin opens a page for each account and sees its owner, users, projects, domains, mail and use of its plan.
- The super admin makes an account for a customer without ever knowing a password.
- An owner gives a person some projects, or only their mail, and nothing else can be reached.
- The super admin can open an account to help, for an hour, and the owner can see that it happened.

## Not in this design

- **A level of resellers between the super admin and owners.** The roadmap has it in phase 5. Nothing here stands in its way: an account would get a parent.
- **One person in several accounts.** Also phase 5. Until then an email belongs to one account, as today.
- Permissions one by one, as in Plesk's long list. Two choices for each project are enough for the cases that are known.
- Branding, prices and invoices.

## Would make it a failure

- Somebody reaches a project they weren't given by any way in: the panel, the CLI, an API key, an AI app, an old address, a live log, a push from Git, a webhook, or code they deployed.
- A new endpoint is added later and nobody notices that it is open to them.
- People who can do something today lose it with the update.
- What the super admin did in a customer's account is recorded as the customer's work, or not at all.

## Words

| Word | Means |
|---|---|
| Account | A customer: projects, domains, mail, a plan and people. Platform admin says "Accounts" where it says "Teams" today |
| Team | The people of an account. "Team" stays in Settings |
| Owner, Admin, Member | As today. Members can now be limited |
| Your profile | A person's own settings. Never called an account, so the two can't be mixed up. Its addresses stay |

"Tenant" stays a word of the code.

## What people see

**Platform admin, Accounts.** One row for each: name, owner, plan, state, people, projects, last sign-in. New ones that wait for approval stay on top. A search field, and "New account".

**One account**, `/admin/accounts/<slug>`:

```
Accounts / Harbor Cafe                         Active        Change plan v   Open this account
Owner: Ana Example, last signed in today

Projects 3 of 5     Domains 4 of 10     Mailboxes 12 of 20     Plan Studio

People
  Ana Example      Owner     Everything                         Second step on
  Marko Example    Member    Website, Shop                      Second step off
  Iva Example      Member    Mail of Website                    Second step off

Projects            Address                 State
  Website           harborcafe.example      Live
  Shop              shop.harborcafe.example Last deployment failed

Opened by platform admins
  24 December, 14:05, Marko, 20 minutes. "Mail didn't arrive"
```

Approve, reject, suspend, reactivate and the plan are here too, as they are on the list today.

**New account:** name, plan, the owner's email. It makes the account and a link for its owner, shown once with "Copy link", as invitations work today. The owner chooses their own name and password. The panel still can't send mail to people, so the admin sends the link.

**Settings, Members**, for owners. Beside the role, each member has "What they can reach":

```
Iva Example     Member

( ) Everything in this account
      [ ] Looks after mail
(•) Only what I choose
      Project      In the project        Mail
      Website      [Nothing        v]    [x] Looks after it
      Shop         [Works on it    v]    [ ]
      Blog         [Nothing        v]    [ ]
```

| Choice | What it allows |
|---|---|
| Nothing, without mail | The project isn't in any list, and its address says it doesn't exist |
| Nothing, with mail | The project is in the list with its name and only the Mail tab |
| Only looks | Sees services, deployments, logs, analytics, domains and state. No values of variables, no connection data of databases, no backups to download, no changes |
| Works on it | What a member can do in a project today |
| Looks after mail | Mailboxes, aliases, forwarding, stopped mail and use, for the mail domains of that project. Adding or removing a domain stays with owners and admins. This is the one thing that a member may do beyond today, and only when an owner ticks it. It can be ticked for somebody with everything too |

The same choice is in the invitation, so nobody has more for a moment. Everybody who is in an account today keeps "Everything in this account", without the tick for mail.

**Mail domains count for a project only when that is written down.** Today a domain without a project shows in every project that has an app on it, which is a guess: two projects under one domain would share its mailboxes. Ticking "Looks after it" for a project whose mail domain has no project asks the owner first to say where it belongs.

**Single sign-on.** Somebody who has an invitation gets what it says, also when they first come through single sign-on. For those without one, its settings get "New people can reach": Everything, or Nothing until an owner chooses. It is Nothing for connections made from now on; those that exist keep Everything, and say so on the page.

A limited person's panel has only what works for them: Projects, their profile, and "+ New" without what makes projects. Team, Usage, Plugins and the lists for the whole account are not shown. If they were given nothing yet, or their last project was deleted: "You don't have any projects here yet. Ask an owner of Harbor Cafe."

**Owners.** An owner can make another person an owner, and an owner can be made an admin while one more owner stays. Today that isn't possible in the panel at all. A platform admin can do it on the account's page, for a customer who lost their owner.

**Open this account.** The admin says why in a sentence and proves it is them: the code of the second step, or their password if they don't have one. Then the panel shows the account as its owner sees it, with a band on every page:

```
You are in Harbor Cafe as a platform admin. 42 minutes left.              Leave
```

It ends with Leave, with sign-out, or after an hour. It holds for all tabs of that browser.

## Approaches

**Limiting people**

| | For | Against |
|---|---|---|
| **One gate in front of every endpoint, closed unless a rule opens it (chosen)** | One place to read and test. A forgotten endpoint is closed, not open | A table of rules has to be kept |
| A check in each handler | Nothing new | About 250 endpoints. One forgotten check is a leak nobody sees |
| Filters in the database layer | Catches everything that reads tables | Docker, mail and DNS aren't in our tables |

**Opening an account**

| | For | Against |
|---|---|---|
| **The admin stays who they are, and works in that account with an owner's rights (chosen)** | The record names the real person. The customer's keys and password are out of reach by nature | A few places must be told that a visit isn't the person's own account |
| Signing in as the owner | Simple | Their record would say the owner did it, and the owner's profile, keys and AI apps would be open |
| Lists for all accounts in Platform admin | No switching | A second copy of every screen |

## How it works

### The gate

`get_current_api_admin` (`app/api/deps.py`) is what every `/api/v1` request passes: sessions, API keys and AI apps. For a limited person it also asks a new `app/services/reach.py`:

1. Find the rule of this endpoint in one table, by its method and path. No rule: 403, "You can use only the projects you were given."
2. The rule says how the project is found (its slug in the path; an app's name; the id of a database, domain, deployment, job, check, bucket or key; a mail domain or mailbox) and what is needed: to look, to work, or mail.
3. A project the person doesn't have answers 404, exactly as one that doesn't exist.
4. Endpoints that answer lists don't get a single project. Their rule says "filtered", and their service starts from the person's projects, never from everything the account's filter lets through: in the platform's own account that filter lets everything through. The list of rules says which: projects, activity, apps, databases, domains, mail.
5. Some of a project's endpoints also answer what belongs to no project, so that it can be moved in: checks, scheduled jobs, buckets, AI keys, DNS, mail. For limited people that part is left out, and moving it in is closed.
6. Endpoints that take a project, environment or app in the body are opened by a rule only when their service checks that value too. Moving something needs both projects.

What belongs to no project (older buckets, keys, checks, mail domains) is only for people with everything. So are webhooks for notifications and the checks under a person's profile: they look personal but tell about the whole account.

The gate stands before the point where AI apps and people part, so both pass it.

The old server-made pages, `/graphql` and signing in to other systems through the panel are closed to limited people altogether.

What they were given is read on every request, so taking it away works at once, also for their API keys, AI apps and a log that is open. An open log checks again every minute whether the person, their key and the project still go together; today it knows only the account.

**"Only looks"** needs more than the gate: the endpoints for variables answer values that aren't marked secret. For these people they answer names only.

**A push from Git** doesn't pass the gate, because GitHub sends it. So a hook remembers who made it, making one is recorded, and a limited person can make one only for the app's own repository. Limiting or removing somebody switches off their hooks for what they lost and tells the owner which. Hooks from before have no name; they are listed for the owner when the first person is limited.

**Code that somebody deploys** runs inside the account's private network, where it can reach the open ports of other projects' apps and databases. So that network becomes one for each project. Databases can only be linked within a project's environment already, so nothing that works today needs the wider one. An app moves over with its next deployment. "Works on it" can be given once all of the account's apps and databases have moved, and the panel names those that haven't.

A test like the one for plugins (`tests/test_plugin_guards.py`) reads all endpoints from the OpenAPI document and fails until each is sorted: a rule, or closed on purpose. A second test goes through every endpoint as a limited person and expects 403 or 404 for things of another project. A third puts a mark into the name of everything outside the person's projects, with or without a project, and searches every answer for it.

### Where it is kept

- `admin_users.reach`: `all` (what everybody has now) or `chosen`, and `admin_users.looks_after_mail` for those with everything.
- `deploy_hooks.created_by`.
- A new table `project_access`: person, project, `project` (`none`, `look`, `work`), `mail` (yes or no). Rows go with the project and with the person.
- `tenant_invites.reach` holds the same choice until the invitation is accepted. Projects deleted meanwhile are left out.
- Only members can be limited. Making somebody an admin or owner sets `all` and removes their rows.
- A new table `account_visits`: admin, account, why, from, until, left.

These come with an Alembic migration, with the next free number.

### Opening an account

`POST /admin/accounts/{slug}/open` checks the code or password (counted by the sign-in limits) and answers with a token of a kind of its own: signed, one hour, naming the visit. On each request the visit must still be open and the person still a platform admin. They then count as an owner of that account, by the same means that AI apps use today to act as an owner (`_person_of_ai_app`): their role, their account's id and the account itself are replaced for this request, all three, and never written to the database.

Closed during a visit: their own profile, second step, API keys and AI apps; single sign-on settings; everything of Platform admin; opening another account; invitations, roles, what people can reach, and removing people, because an admin could otherwise let themselves in for good. Those that a customer needs help with are on the account's page in Platform admin. The old dashboard under `/classic` is closed too, because it wouldn't know that this is a visit.

Everything they change is recorded in the account, under their own name with "platform admin", for which records get a field of their own. The account's owner sees it in Activity, and the visits themselves in Settings, Members. Opening and leaving are recorded too. Not everything is recorded today: deployments, rolling back, variables by the older way, hooks, previews and DNS settings leave no record, and some records don't say which account they are about. That is put right in this step, for everybody, because a visit is only as honest as the record.

The console keeps the token in a cookie of its own beside the session, so leaving is deleting it.

### Endpoints, CLI and AI

- `GET /admin/accounts`, `GET /admin/accounts/{slug}`, `POST /admin/accounts` (name, plan, the owner's email; answers with the link once), `POST /admin/accounts/{slug}/open`, `POST /account-visit/leave`.
- `PUT /team/members/{id}/reach`, and `reach` in the invitation. `POST /team/members/{id}/role` accepts `owner`.
- `tetra accounts list|show|new`, `tetra team members|invite|reach`. Opening an account is only in the panel: the CLI keeps one sign-in, and a command run in the wrong account would be an easy mistake.
- AI apps have the reach of their person. No tool changes people or opens accounts.
- The endpoints for teams that exist (`/tenants/…`) stay as they are.

### Plugins

A plugin says of each thing it adds to the panel whether it works for limited people, in its manifest; if it says nothing, it is hidden from them. The capabilities the console asks for leave out the rest, as they do for roles today.

## Order

Each is at least one pull request of its own and useful alone.

1. **Accounts:** the list, the page of one, a new account with a link for its owner, making owners. The Migration Center needs only this.
2. **What people can reach.** First a network for each project, then the gate, then the choice in the panel. The biggest and the one where a mistake matters most. An independent reviewer tries to get past the gate before it is done.
3. **Opening an account.**

## Done when

- The super admin makes an account, its owner signs in with the link, invites a member with one project, and that member sees one project, in a browser test against the real backend.
- The three tests of the gate pass, and removing any single rule makes one of them fail.
- A person who was taken off a project can't deploy to it with a hook they made before, and an app they deploy elsewhere can't open a connection to it.
- Somebody with "Only looks" finds no secret in any answer: the test puts known values into variables, connections and logs' settings and searches all answers for them.
- After the update everybody in an account can do exactly what they could before. A test compares every endpoint for an owner, an admin and a member.
- A change made during a visit shows the admin's name in the account's Activity, and an hour later the token is refused.
- Phone and desktop, light and dark, by keyboard.

## Calls made while writing this, for the owner to check

- The page is called Accounts and the people stay a Team.
- Members can be limited; admins and owners can't.
- An owner always sees when a platform admin was in their account, and why.
- Looking after mail can be given to a member who can otherwise change no mail.
- Each project gets its own private network, before anybody can be given work on only some projects.
- During a visit nobody can be invited or given more rights.
- Opening an account asks for a code or password again, and there is no way to do it from the CLI.
