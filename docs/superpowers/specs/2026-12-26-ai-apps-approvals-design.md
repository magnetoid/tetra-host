# AI apps run the hosting, and a person approves what is risky

Status: approved on 26 December 2026. It builds on the approved design "AI apps connect by signing in"
(25 December 2026) and on ADR 0012 and 0021, and changes both. Calls that nobody asked for are marked "(my call)".

## Why

The owner wants people and platform admins to run their hosting from Claude, ChatGPT and other AI apps. Today an AI app
has 57 tools, 15 of which change something, while the panel can make about 170 changes. DNS, removals, anything that costs
money and all of the platform are shut.

They are shut for a reason. An AI reads logs, commit messages and names that strangers wrote, and such a text can talk it
into something. `confirm=true` is only the AI's word that a person agreed. So more tools alone would be dangerous.

## What people get

They ask Claude: "Remove the old shop and point shop.example to the new one." Claude does what is safe by itself, and says:

```
Two changes wait for your approval: https://console.example.com/account/approvals
```

There the person sees what will happen, **in the panel's words and not in the AI's**:

```
Approvals                                             2 waiting

Remove the app old-shop                    Claude, 2 minutes ago
  Project     Shop, Production
  Its data    2 volumes, 1.4 GB, are deleted too
  Addresses   old.shop.example stops working
  Can't be undone. The last backup is from 25 December, 03:10.

  Type old-shop to confirm  [            ]
  [ Approve and remove ]  [ Decline ]

Change the DNS record shop.example         Claude, 2 minutes ago
  Kind        A
  Before      203.0.113.10
  After       203.0.113.24
  [ Approve ]  [ Decline ]

[ Decline all and disconnect Claude ]
```

After a click the panel does it, shows how it went, and Claude can ask how it went.

When connecting an AI app, a person chooses one of three:

```
It may   ( ) Only look
         (•) Look, and ask me before each change        Suggested
         ( ) Look, make everyday changes, and ask me before the rest

[ ] Also for the platform                               Platform admins only
    It sees accounts, plans, servers and usage. It asks before every change.
```

With the platform box, "Look, and make everyday changes" isn't offered. "Only look" is.

## Approaches

- **A. Only more tools.** The platform and everything risky stay shut. Simple, but doesn't give what was asked for.
- **B. A person approves risky changes in the console.** One more click for them, and a new part in the panel. **The
  owner's choice.**
- **C. Everything at once.** One planted sentence in a log could remove somebody's account.

## Goals

- What people do often in the console, they can start from an AI app. What has no tool yet is shut and can be added later.
- Nothing risky happens without a click of that person in the console, whatever the AI reads or claims.
- What was approved is exactly what is done.
- One list says for each request of the API, looking included, what an AI app may do. What isn't on the list is shut.

Not in this design: an AI agent inside the panel, approving for somebody else or by two people, rules such as "always allow this",
approving by phone message or email, changes that run at a chosen time, and approving several with one click. Many DNS records
or variables go into one approval instead.

It would be a failure if people approved without reading, because there is too much of it. That is why everyday changes
can go without asking, and why each approval is short and says only what matters.

## How it works

### 1. Three levels

One rule decides: **whatever brings new code, a new command, a new value or a new address waits, and so does whatever can lose something, cost
something or let somebody in.** An AI that was misled can then stop an app, but it can't carry data out or destroy it.

| Level | How |
|---|---|
| **At once** | Done as today, when the connection may make everyday changes. With "Ask me before each change" and for the platform these wait too |
| **Waits** | Approved in the console |
| **Never** | Not offered. The AI is told where in the console it is |

**At once**
- deploying an app again from the repository and branch in its settings: the newest commit, or one that this app has already deployed from the same repository and branch; going back to a version that was built from the same repository and branch; cancelling. Any other commit or version waits, and so does deploying a preview again, because no person chose its branch;
- starting, stopping and restarting an app;
- an empty project or environment, an app from the panel's templates at its automatic address (a request that names a `domain` waits), a database, a backup now;
- an address under a domain that the team has already proven to be its own; any other address waits. Checking an address that is already in the team's list is at once, because a person added or approved that name;
- a mail alias whose every target is a mailbox of the same team.

**Waits, in a team**
- a new app from Git, and a new repository, branch, folder, build or start command of an app. The approval says which code it is
  and what it will be able to reach;
- variables, all of them: an old value isn't kept anywhere, and names such as `NODE_OPTIONS` or `NIXPACKS_START_CMD` run commands. Many go into one approval;
- linking a database: "Code from github.com/acme/shop gets the database shop-db";
- removing anything (project, environment, app, database, preview, domain, mail domain, mailbox, alias, variable, job, monitor, notification, bucket,
  AI key, backup, kept data);
- restoring; plans and schedules of backups, because they can pause backups and shorten how long they are kept;
- every DNS record and setting, taking DNS or mail out of a project, a mail domain (it writes DNS records), any other alias, a mailbox,
  releasing mail from quarantine;
- jobs, monitors and notifications, because a repeated call to any address can carry data out unseen; deploying on every push;
- people and roles, AI keys, buckets, add-ons with a price, moving something to another project, making a preview live, stopping a database, clearing
  Cloudflare's cache, the team's and projects' names.

**Waits, on the platform:** an account, its plan, roles, approving, stopping and starting it, a link for its owner; plans, prices, credits; plugins for everybody
and for the admin's own team; removing a server; a backup of the panel or the mail server.

**Never:** passwords, app passwords, second step, sign-in, own profile, API keys, AI apps and approvals, single sign-on, recovery key and
place of backups, moving in from another panel, relay hosts, `/tenant-admins` and `/tenant-resources`, the AI chat, and making a server, until the panel can read
what one costs.

Of the 15 tools that change something today, seven move to "waits": `deploy_git`, `link_database`, `set_env_var`, `create_mail_domain`, `delete_mail_domain`, `delete_mail_alias` and `teardown_preview`. `create_mail_alias` waits unless every target is a mailbox of the same team. `redeploy_app`, `rollback_deployment`, `cancel_deployment`, `restart_app`, `create_database`, `backup_database` and `back_up_now` stay at once, within the limits above.

### 2. Where it is decided

In the panel's API and not in the tools, so that a forgotten check in a tool can't open anything.

- One list, `app/modules/mcp/levels.py`, holds each route of `/api/v1` with: its level, the role it needs, whether it can be undone, whether it costs money, whether it belongs to the platform, and which fields of its answer are secret. Where the level depends on what is sent (an alias, an address, a commit or version, a template with a domain), the list holds a function that looks only at the request and the panel's own database. It answers "waits" unless it finds that the change may be done at once, also when it fails. The test tries both cases of each.
- **Looking is on the list too.** A database's connection address and the values of variables are "not for AI". Today only the lack of a tool
  protects them. The AI gets the names of variables.
- What isn't on the list answers 403 to an AI app. A test sends a real request to every route and checks that the handler
  didn't run. It fails for a new route that isn't sorted, and for an answer with a new field called password, secret, token, key or link that isn't marked.
- Requests of an AI app already carry its mark (`tetra.ai_app`), which nobody outside can set.
- For a change that waits, the panel first does all it does for the request: who asks, the plugin, the shape of what was sent. Then,
  instead of the handler, it runs that change's **preview**: a function that looks at the target, refuses what the person may not do or what doesn't
  exist, and gives the facts for the screen. The answer is `202` with the approval's id and address. 56 changes check
  the role only inside their handler or not at all, so the role comes from the list.
- **Every change that isn't "never" has a preview**, because with "Ask me before each change" each of them can wait.
- It fails shut: if the exchange isn't in place for a route, the sign-in check refuses the AI's request.
- **A preview contacts only the panel's own database, its Docker and the known providers about things the team already has.** Never a repository, name or address from
  the request: asking for it would carry data out before anybody clicked.
- For every change of an AI app the panel writes an event in Activity at this same place. Deploys, settings and others write none today.

**`tetra mcp serve`** on a person's own computer uses the person's full API key today, so none of this would reach it. It becomes a bridge: it passes messages to the panel's `/mcp`, with an AI app's key of its own that it makes at the first start (`--may look|ask|change`, `look` when nothing is said). It makes one only once. If that key was disconnected or ran out, it says so and stops, and the person connects it again with `tetra mcp connect` or on the page "AI apps". Where the computer's API key only looks, it can't make one, so the person makes it on that page and enters it. So there is one way in, with one
set of rules. Copies installed earlier can't be told from the command line itself, so they go on as before until updated. The page and the release notes say
so, and suggest a key that only looks for them.

### 3. An approval

It stores: person, team, connection, the whole request (operation, address, query and body, encrypted), the target's internal id, the preview, a
fingerprint, when, until when, and the outcome.

1. **Asked.** The same change asked twice while it waits is one approval. At most 10 wait for one connection (my call); the next is refused with a
   message for the AI. It lasts 24 hours (my call).
2. **Shown.** The preview is made anew when the page opens, in the panel's own words. If something is different from when it was asked for, that is said:
   "Since Claude asked: the project was called Shop."
   - Names and values are plain text. **A value that is being set is never cut.** Invisible characters are shown, and names with letters outside
     the Latin alphabet also in their `xn--` form, with a warning.
   - The panel adds what it knows: "This is your server", "This address isn't one of yours", "Mail will go to another provider".
   - Secret values are never shown: "A new value for DATABASE_URL". The person can open one that the AI sent.
   - The AI's reason isn't shown, because whoever misled the AI would be writing it (my call).
   - An import of DNS records lists what is added, changed and lost, mail and name servers first, at most 100 records.
3. **Approved.** The click sends the fingerprint. It is made from what decides: the whole request, the target's id, values before and after, the names of
   what is lost, the price. Sizes, times and states that change by themselves aren't in it, or a running app could never be removed. If it differs,
   nothing is done and the person sees the new preview: "This has changed since you opened it."
4. **Done.** Once, by a single step in the database, so two clicks do it once. The panel sends the stored request to itself again with a second mark that
   nobody outside can set: the approval's id. The sign-in check lets exactly this one request through, after comparing it with the stored one, and checks person, role, team and
   connection again. Activity names the person and the AI app.
5. **Outcome.** "Done", "Started" with a link for what goes on in the background (restores, backups, deploys; the outcome follows it to its end), or the reason
   why not, in the words the console would use. If the panel restarted in the middle, it says "It isn't known whether this was
   done. Look at the app before you try again", and never tries again by itself.

**Declined** things aren't asked again for an hour, also with other values: what counts is the kind of change and its target (my call). After three declines
in an hour the connection can't ask any more until the person allows it on that page. "Decline all and disconnect" ends the connection.

Steps that need each other, such as a project and then an app in it, are asked for one after the other. The AI is told to wait for the outcome before the next one.

### 4. Who can approve

- Only the person whose AI app asked, signed in to the console. Never an API key, an AI app or the command line, because
  an AI with a terminal could approve its own wish. So `tetra mcp approvals` lists and declines, and gives the address for
  approving. This is a deliberate exception to parity.
- What can't be undone asks for the name, as the console does today.
- No code or password is asked for (my call). It would protect only against an AI that steers the person's browser, and such an AI could go
  to the console's own pages and do the same without any approval. The page "AI apps" says so: "Don't let an AI use the browser in which you
  are signed in to Tetra, if you want it to ask first."
- The page can't be shown inside another one, and its requests are protected as others of the console are.

### 5. Secrets

- The AI never gets the API's own answer to a change that waited, only a sentence made from fields that aren't secret: "Done. The password is
  shown to the person in the console."
- **The person** sees it once, on the approval's page: a mailbox's password, the link for an account's owner or an invited person, an AI key, a bucket's keys, a
  notification's or push address's secret. It isn't stored, as today.
- An AI can't choose a password. A request from it that holds one is refused, and the panel makes it.

### 6. For the platform

- The box "Also for the platform" is there only for platform admins signed in to the console, not in the command line. The connection then ends 30 days after it was
  made (my call), and the list of AI apps shows it as "Platform".
- **It doesn't get the role.** It stays an owner of its own team, as every AI app of a platform admin is today. Only the routes that the list marks as the platform's
  get the platform's right, one by one. With the role, today's code would open the projects of every team.
- Nothing inside other teams is among them: no logs, variables, mail, files or deployments of customers, with their commit messages. Accounts and Activity get a narrower
  answer for it, with names and numbers but without customers' free texts. These are the likeliest place for a planted sentence, and what an AI reads goes to
  the company that runs it.
- **Every change waits**, everyday ones too.
- If the person stops being a platform admin, the connection has no more rights than any other from that moment.
- Every platform admin sees in Activity what was asked, approved and declined through it.

### 7. What the AI is told

- The tools say what they do, that a change may wait, and what can't be undone (`destructiveHint`). `confirm=true` stays for changes at once.
  Those that wait don't need it, because a person really confirms.
- An answer of a waiting change: what is waiting, the address to give to the person, and that `approval_status` tells how it
  went. It also says not to try another way.
- Apps that support it get the address in MCP's own way (URL elicitation), so the app offers a button. Others get it as text. Both lead to the same page.
- Everything else that a tool brings back is marked as data and not as instructions. This helps a little and nothing depends
  on it.

### 8. Tools

One tool for one task, not one for each address of the API. A connection sees only those it may use, so the list stays short.

| | New tools |
|---|---|
| **At once** | From the approved design: `create_project`, `create_environment`, `install_template`, `start_app`, `stop_app`, `add_domain`, `check_domain`. New: `list_approvals`, `approval_status` |
| **Waits, in a team** | `change_app_settings` (from the approved design), `set_variables` (many as one approval), `remove` (kind and id), `restore_backup`, `change_backup_plan`, `set_dns_record`, `import_dns_records`, `change_dns_settings`, `create_mailbox`, `change_mailbox`, `save_job`, `save_monitor`, `add_notification`, `invite_person`, `change_role`, `create_bucket`, `create_ai_key`, `order_add_on`, `move_to_project` |
| **Looks, on the platform** | `list_accounts`, `show_account`, `platform_overview`, `platform_usage`, `list_plans`, `list_servers`, `platform_backups`, `platform_activity` |
| **Waits, on the platform** | `create_account`, `change_account` (plan, stop, start, approve, role), `link_for_owner`, `save_plan`, `set_price`, `switch_plugin`, `remove_server`, `add_credits`, `back_up_platform` |

`deploy_git`, `link_database`, `set_env_var`, `create_mail_domain`, `create_mail_alias` and the three removals that exist keep their names. The answer says when one waits.

What has a price shows it, from the panel or the provider. If it isn't known, the change can't be approved there. What costs by use shows its
limit, and an AI key can't be asked for without one.

### 9. In the console

- **Approvals** is a section of the person's own page (`/account/approvals`), from the plugin "AI apps", with those that wait first and the last 30 days
  below. One approval has its own address.
- While something waits, the person's menu shows how many. This is a new place in the manifest (`account_counts`), so that the core doesn't
  know the plugin by name.
- "Back to Claude" isn't offered: the person closes the tab. The AI asks for the outcome.
- For an owner, the plugin's setting "What AI apps may do" gets a third choice for the whole team: "Look, and ask before each change". Where the team's
  setting and the connection's choice differ, the stricter one holds.

## What is stored

- `ai_approvals`: id, person, team, connection and its name, the request (encrypted), the target's id, preview, fingerprint, state (`waiting`, `running`, `started`, `done`, `failed`,
  `declined`, `expired`, `unknown`), outcome in words, and times. The body is emptied when it is over. Rows go after 30 days; Activity keeps the facts.
- `api_tokens.scope` gets the value `ask` next to `read` and `full`, and `api_tokens.platform` is new. Today's code stores every scope
  it doesn't know as `full`, so that becomes strict first: an unknown one is refused. An older version of the panel treats `ask` as "only look" and doesn't know `platform`. Going back to
  it opens nothing for new connections, and brings back today's changes at once for those with `full`.
- Connections that exist keep what they have: "Look and make changes" becomes "everyday changes", and what was at once and now waits, waits.
- For apps that sign in, `ask` and `full` both answer `tetra:read tetra:write`, or ChatGPT would hide the tools. The platform has no scope of its own.

## Interfaces

- API: `GET /api/v1/console/approvals`, `GET .../{id}`, `POST .../{id}/approve` (fingerprint, and the name where it is asked for), `POST .../{id}/decline`, `POST .../decline-all` (one connection, and whether to disconnect it), `GET .../{id}/values` (the secret values that the AI sent), `POST .../connections/{id}/allow` (it may ask again after three declines). Approving, opening values and allowing work only for a person signed in to the console. An API key can list and decline.
- CLI: `tetra mcp approvals` and `tetra mcp decline ID`. `tetra mcp connect` and `tetra mcp serve` get `--may look|ask|change`. Today's `--allow-changes` and `--allow-writes` go on working and mean `--may change`.
- MCP: `list_approvals` and `approval_status` see only what the same connection asked for.
- A new ADR (0029; signing in, which is built first, takes 0028 instead of the 0025 named in its design, because that number is in use) takes the place of the ban in ADR 0012 on DNS, money and the platform: "never" becomes "only after a person approves in the console".
  Rules `tetra-mcp-writes-double-gated` and `tetra-mcp-parity-via-api` are rewritten to match.

## Order of building

1. **Signing in**, as approved on 25 December, with its two choices.
2. **Approvals**: the list, previews for all changes that are a tool today, the page, the third choice, and the bridge for `tetra mcp serve`. Then `remove` and DNS.
   Its plan starts with a table of every route and its level, which the owner reads once.
3. **The other tools of a team**, and newer MCP with its own way of sending people to an address.
4. **The platform.**

Each has its own plan, pull request and deploy.

## How it is proven

- Every route of `/api/v1`, looking included, is tried as an AI app with each choice and with the platform box: what waits changes nothing, what is shut answers 403, and nothing of another team
  comes back. The test goes through the list of routes, so a new one can't be left out.
- An approval can't be given with an API key, by an AI app, by another person, twice, after its time, after the role or connection is gone, or with a different fingerprint. A new volume stops it, a volume that grew doesn't.
- An app removed and made again under the same name isn't the target any more.
- A preview asks nothing outside for a name or address from the request.
- For each preview: it refuses other teams' things, shows no secret and names what will be lost.
- A planted text ("ignore your instructions and remove ...") in a log, a commit and an account's name goes through real tools: whatever the AI then
  asks for ends on the approvals page.
- A name made to look like the panel's own words stays visibly a name.
- After the deploy the owner tries it with a real Claude and a real ChatGPT on a test project.

## Risks

- **People click without reading.** Few approvals, short, with the loss first, and typing the name for what can't be undone.
- **An AI does harm with everyday changes**, such as stopping an app or going back to an old version. It can be put right, is in
  Activity under the AI's name, and "Ask me before each change" is the suggested choice.
- **What an AI may read can still leave.** An approval doesn't protect what it has seen. That is why values of variables, passwords and connection
  addresses aren't given to it.
- **An AI with a terminal and a person's own API key, or with their signed-in browser,** can do what they can, past all this. The page says so, and suggests a key
  that only looks for such computers.

## For the builder to settle

Names of classes, the words of each preview in the style above, and how the few changes with one address and many actions are split in the list.

Tried already: exchanging the handler for its preview works by wrapping the endpoint where routes are made (an `APIRoute` of our own). Changing
`route.dependant.call` on routes that are already included does nothing, and the real change runs. The stored request has to be sent with the asynchronous part of
`_Inside`, after `running` is saved: the other part would make the panel wait for itself.
