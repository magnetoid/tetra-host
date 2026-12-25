# Migration Center: sites from Plesk

Status: approved by the owner on 25 December 2026. Not built yet.

## Why

The owner wants to leave Plesk, site by site and without fear. The Migration Center was designed on 23 December for apps from Coolify (`2026-12-23-migration-center-design.md`, approved, with a plan). This design adds what Plesk needs: one list of every site on the server, and a way to move a WordPress site or plain pages with the same six steps.

Two things were learned from reading the server on 25 December:

- **More than half of the sites in Plesk are only a door.** Plesk answers their address and passes visitors to an app that runs in a container, mostly from Coolify. Those move with what is approved already.
- **Nearly all others are WordPress**, with files, a database, scheduled tasks and sometimes Redis. Tetra has nowhere to put them yet. A few are plain pages. There is no other PHP program among them.
- **No two sites share a folder or a database**, but some share a user of the system, and with it FTP and scheduled tasks. Many folders aren't Plesk's usual `httpdocs`.

## The road, renewed

| | | |
|---|---|---|
| 1 | Accounts, first part | `2026-12-25-accounts-design.md` |
| 2 | **The root helper and the list of all sites**, only looking | here, and task 4 of the plan of 23 December |
| 3 | Apps from Coolify, with the switch of visitors | approved on 23 December |
| 4 | **WordPress and plain pages** | here |
| 5 | Coolify's standalone databases, addresses split by path, passwords at its proxy | later |
| 6 | Mail and DNS from Plesk, each its own decision | later |

Turning Plesk off comes after 6. It also needs mail, DNS and certificates to work without it, so it isn't promised here.

## Goals

- The super admin sees every site on the server, what it is, whose it is, where it stands and what is in the way.
- A WordPress site moves with a proven copy, a few minutes offline, and one button back for seven days.
- The site works as before: the same addresses, the same files, the same PHP version, forms that send mail, tasks that run.
- Nothing in Plesk is deleted by Tetra, ever.

## Not here

- Mailboxes and DNS. They stay where they are. The server's address doesn't change, so moving a site needs no change of DNS.
- Sites on other servers, cPanel, and moving several at once.
- Other PHP programs. Each keeps its database settings in its own way, and there is none here.
- WordPress networks (multisite), and sites that share a folder or a database with another. They show "Can't move yet".
- A WordPress manager: updates, copies for testing, themes. A later step for all sites, moved or new.
- FTP. After the move there is none, and the check says so. SFTP is the first thing to add if somebody misses it.

## Would make it a failure

- An order or a message that came in during or after the switch is lost.
- Visitors get old pictures or styles from Plesk after the move, mixed with the new site.
- The trial copy mails or charges real customers.
- The old site's scheduled tasks keep running beside the new one's.
- A site is found hacked and is moved with it, unseen.

## What people see

**Platform admin, Migration.**

```
Migration
Everything on this server that Tetra doesn't run yet.

24 sites    3 moved    11 can move    10 need something             Look again

Site               What it is            From      Goes to         State
harbor.example     App in a container    Plesk     Harbor Cafe     Moved, 5 days left to go back
blog.example       WordPress, 0.6 GB     Plesk     Harbor Cafe     Trial copy ready
studio.example     WordPress, 28 GB      Plesk     North Studio    Needs 40 GB more space
tools.example      App in a container    Coolify   Choose          Can move
old.example        Files, no database    Plesk     Choose          Can move
api.example        Something else        nginx     Choose          Leads to a program outside Docker
```

One list for everything, so nobody has to know where a site lives. It's read from Plesk, Docker and nginx together: a Plesk domain that only passes visitors to a container is one row, shown as that app.

**One move** has the steps of 23 December: Check, Back up, Trial, Switch, Watch, Finish. For WordPress the check shows:

```
blog.example                                               Goes to  Harbor Cafe / Blog   Change

  WordPress 6.8, PHP 8.4, 0.6 GB of files, database 85 MB, 12 plugins
  ok     Enough space for a backup and a copy
  ok     Files are WordPress's own, nothing changed in its core
  look   Sends mail through this server. Say which mailbox sends it after the move
  look   2 scheduled tasks. One calls wp-cron and moves. One runs a script: read it first
  look   3 FTP users in Plesk. There is no FTP after the move
```

"ok" is fine, "look" must be read and ticked by the admin, "stop" can't be moved yet.

**The trial** opens at an address of its own under the panel's domain, behind a password shown there and closed to search engines, so that the admin and the customer can click through the copy.

## Approaches

**Where a WordPress site lives in Tetra**

| | For | Against |
|---|---|---|
| **One app of its own kind, "site": PHP with Apache, and its MariaDB and Redis beside it in the same stack (chosen)** | Alone on its own network. The database keeps its name, user and password. It is backed up on and off the server today, as every database inside an app. A trial is a second stack that shares nothing | An image to maintain for each PHP version. The database has no page of its own |
| The same with a managed database of Tetra | A page for the database | Managed databases are on a network that all apps of an account share, count against its limit, and aren't in the off-server backups yet |
| The WordPress template from the catalog | Exists | Another database setup, no control over PHP version, folders or mail. Moved sites would break in small ways |
| One shared PHP server for all sites, as Plesk has it | Uses less memory | A break-in on one site is next to all others. A second kind of hosting beside the engine |

**How the files get out of Plesk**

| | For | Against |
|---|---|---|
| **Read them directly, with a small root helper (chosen)** | Exact, fast, repeatable for the final copy. Plesk isn't loaded | The helper must be written carefully |
| Plesk's own backup | Supported by Plesk | One big archive in Plesk's format, everything twice on a full disk, no quick second copy |
| A WordPress plugin that exports | No root | Fails on large sites, changes the live site |

**How visitors are switched when Plesk serves the site itself**

| | For | Against |
|---|---|---|
| **A marked block in the site's `vhost_nginx.conf`, which Plesk keeps and includes (chosen)** | Plesk goes on renewing the certificate. Taking the block out is the way back | See "Proven first" |
| An nginx file of our own that wins over Plesk's | Full control | Certificates and Plesk's changes would have to be followed by us |
| Changing DNS | No change on the server | Hours until everybody sees it, no quick way back |

## Proven first

Plesk's file answers pictures, styles and downloads by itself, in a rule that comes **before** the place where our block is included. A plain "pass everything on" there would mix old files into the new site. The block therefore has to act before nginx chooses a rule: for the whole site, except the addresses that renew certificates, it answers with an internal code that leads to the new app (`return` and a named `error_page`). It sends plain http to https itself, because it goes around Plesk's own rule for that.

Before anything else of step 4 is built, this is tried by hand on a test subdomain in Plesk: pages, pictures, uploads, forms, large files, a certificate renewal, websockets, Plesk rebuilding its files, and the way back. Plesk includes the file only when it existed as Plesk last wrote its own, so the helper has Plesk write them again, looks in `nginx -T` that the block is really there, and on going back empties the file instead of deleting it. If it doesn't hold, we come back to this choice.

## How it works

### Looking

The helper of 23 December gets a second duty, reading Plesk. It stays one small root program outside `/opt/tetra-host` that does a few named things and trusts nothing in a request. New ones:

- **sites**: Plesk's domains with their real folder, their customer's name and email, kind, PHP version, sizes, names of databases, number of tasks, mailboxes and FTP users. No passwords, no contents.
- **take**: a copy of one site's files and a dump of its database. The first is full, the next only takes what changed. It reads as the site's own user and follows no links out of its folder, so a site can't make it read the server's secrets. It writes to a folder of root's that the panel can only read. Unlike the others it can take long, so it reports how far it is and doesn't hold up the rest.
- **pause** and **resume**: visitors get "Back in a few minutes" (503, with when to ask again, so that payment services do). The site's PHP and FTP in Plesk stop, and those lines of scheduled tasks that are this site's, not those of a neighbour with the same user.
- **route** and **back**, as before, now also for a site that Plesk serves itself. Route has two parts: first only the panel's own check gets through, then everybody.

The panel never gets Plesk's password. The list is read when somebody opens it or presses "Look again", at most once a minute.

What a site is, is decided in this order: it passes visitors to a container (then it's that app); it has `wp-config.php` in its folder or the one above (WordPress); only pages and files; something else. "Something else" is never moved, only shown.

### Whose it is

Each move goes to an account and a project. The panel suggests the account whose owner has the email of the Plesk customer. Otherwise the admin chooses, or makes a new account there and then. Passwords don't move: the owner gets the link of the new account.

### The new home

An app of a new kind, `site`, beside those from Git, templates and imports. Unlike an imported app it has variables that can be changed, domains, restart, and an update of its image. It has no Git.

- **Image** `tetra-php:<version>` for the PHP versions that are used here, built on the server from the official PHP image with Apache, with the extensions Plesk has on for that site and the site's PHP settings, those in `.user.ini` too, which some firewalls inside WordPress need. It refuses what Plesk's WordPress protection refused: running PHP from uploads, reading `wp-config.php`. It takes https and the visitor's address from our router, and from nobody else; without that, signing in loops and firewalls block everybody.
- **Files** in a volume, at **the same path as in Plesk**, because paths are written in databases and settings of many sites. The folder is the one Plesk names, not an assumed `httpdocs`, together with a `wp-config.php` one level up. Files that the site includes from elsewhere, and links out of its folder, stop the move. Apache runs as a user of its own that owns the files.
- **Database**: MariaDB, a version still cared for, on the site's own network. Name, user, password and table prefix stay; only the host changes in the copy's `wp-config.php`. The dump is of that one database, with `utf8mb4`, without the owners of views and triggers, and the number of rows of each table is compared after it is filled.
- **Redis**, when the site uses it, the same way, with its host changed too. A leftover file of an old cache plugin is reported, not carried.
- **Mail**: the site sends through a mailbox that the admin enters or chooses, wherever that domain's mail lives now, and always as that mailbox, with the visitor in "Reply to". A site with a mail plugin of its own keeps it. The domain is never added to our mail server just to send: mail to it would then stop reaching its real mailboxes.
- **Visitors** come through the router, as for every app with a domain of its own, so Analytics, Domains and Security work. The domain counts as proven, because this server already answers for it.
- **Tasks**: those that call an address become scheduled jobs of the project, with the hour changed from the server's time to UTC. The others need a look, and the move waits until the admin says it can go without them. Schedules such as `10-50/10` are accepted by the jobs today but never run; that is repaired first.
- **Limits** for memory and processor as the account's plan says. The check says whether the plan has room for the site.

### Trial

It starts from the backup, so it proves the backup. It has a stack, network, database and volume of its own.

**It has no way to the internet**, so it can't mail, charge or call anybody, whichever plugin does it; `mail()` is caught and shown as "3 messages would have been sent". WordPress' own tasks are off, or overdue ones would start with the first visit. The admin can open the internet for a trial after reading what that may cause.

WordPress sends visitors to the address in its settings, which is the live site. In the trial that address is replaced, also in links in its pages, so nobody orders in the real shop by mistake.

The panel compares up to 20 addresses, from the site's own sitemap and the admin's list, asked with the real name: status, redirect, kind, title, amount of text (within 5%), and whether each picture and style on it answers. The PHP errors that the copy wrote are shown too.

A search for signs of a break-in runs on the copy: files of WordPress's core that differ from the official ones, and PHP in uploads. Something found means "look", with the list of files.

### Switch

1. Compare the live site again. Remove the trial.
2. Pause the old one, and wait until its running requests end. Visitors see the pause until step 6.
3. Take what changed since the backup, and a fresh dump.
4. Fill the new volume and database, start, compare on its own.
5. Route only the panel's check through the real address, and compare there. Look once more whether the old database or files changed since step 3; if they did, stop.
6. Open it to everybody, and start the new tasks.

Up to step 6 every failure, also a restart of the panel or the server, gives the old site its visitors and tasks back by itself. Nothing was written to the new one, so nothing is lost. **After step 6 it never goes back by itself**, because there may be orders in the new one. If the site stops answering then, the panel says so loudly and a person decides.

The panel shows the expected time offline before the admin types the site's name to confirm. It counts from the first copy: a site under 1 GB should take a few minutes.

### Watch, go back, finish

For seven days Plesk's copy waits, untouched. Going back takes less than a minute. What was written since the switch stays in Tetra and **doesn't** go back: the panel says how many posts, comments and orders that is before it asks, and makes a backup of them.

Finish is offered only when the site has a backup off the server. The domain **stays in Plesk**: Plesk still answers for its name, renews its certificate and may keep its mail and DNS. The panel says that only the old files and the old database can be deleted there, by the owner, and never the domain or the subscription.

### Space

A move needs room for a backup and one copy, about twice the site, because the trial goes before the switch fills the new one. 20 GB must stay free, as on 23 December. A site that doesn't fit is told so with the missing amount. With storage off the server connected, the backup goes only there, which halves it. So: connect that storage first, move small sites first, and delete the old files of finished ones before the largest.

### Who may

Platform admins only. AI apps can read the list and a move, and start nothing. The CLI gets the same as the panel: `tetra import sites`, and the present commands take a domain as well as an app.

## Done when

- The list on the owner's server names every site that Plesk, Docker and nginx have, each once, and it took under ten seconds.
- A made-up Plesk site with a shop, a form, a task and Redis is moved in a test while something orders all the time. Every order that was confirmed is in the new shop.
- Each way the switch can fail before it opens, and each place the panel can stop, has a test that ends with the old site answering and its tasks running. After it opens, the same tests end with the new one untouched and a warning.
- A trial of a site that sends mail, by `mail()` and by a plugin, sends none and reaches nothing outside.
- A folder with a link to a file of root's is refused by the helper.
- The first real sites: one small WordPress of the owner's own, watched for seven days, then the rest from small to large. Each switch needs the owner's yes.

## Calls made while writing this, for the owner to check

- One list for Plesk, Coolify and nginx, instead of a page for each.
- The site goes offline for a few minutes with a friendly page, rather than staying open and losing what is written meanwhile.
- Nothing is deleted in Plesk by Tetra.
- A moved site brings its database along in its own app, instead of a managed one.
- Once visitors are in, only a person takes the site back.
- Trials have no internet unless the admin opens it.
- Mail and DNS don't move together with a site.
- No FTP at first.

## Left to the builder

The exact nginx block after the trial of it, how the difference is copied, names of files and tables, and the texts of the check within the console's rules.
