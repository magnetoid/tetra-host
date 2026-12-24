# Backups on the server and off it

Status: approved by the owner on 2026-12-23. Not built yet.

## Why

Today only managed databases can be backed up, and only to the disk they already live on. If that disk or server is lost, everything on it is gone. The files of apps, a database that an app brought along, Redis and the panel itself have no regular backup.

The owner asked for both: backups **on the server** for a quick restore, and **off the server** for a disaster.

## What people get

**Project settings, Backups.** One schedule for everything in the environment.

```
Shop  /  Settings  /  Backups                          Production

Back up every day at   03:00 UTC
Keep on this server    3 days
Keep off the server    30 days                         Save

What is backed up       Last backup      Here   Off the server   Last proven
  orders (Postgres)     Today, 03:00     Yes    Yes              Sunday
  shop-web files        Today, 03:01     Yes    Yes              Sunday
  shop-web database     Today, 03:01     Yes    Failed, trying again

  Back up now                                          All backups
```

**Restoring.** Choose a backup, then one of these:

- **Into a copy** (databases): a new database beside the present one. Look at it first, then point the app at it.
- **Replace what is there** (databases and files). The panel makes a backup of the present state first, so this can be undone. The app is offline meanwhile, and the panel says so before.

**Platform admin, Backups.** All teams, what failed, how much space is used in each place, when the panel itself was last backed up and proven, and the state of the storage.

## Approaches

| | How | Good | Bad |
|---|---|---|---|
| **A. restic, run in a container** (recommended) | A known open-source backup program writes to a folder on the server, then copies to storage elsewhere | Encrypts before anything leaves. Stores only what changed. Backups can be read without Tetra. Nothing to install on the server. The roadmap already names it | One more image to keep up to date |
| B. Own archives sent to storage | Each night a full archive per app and database | Simple to follow | A 16 GB app is sent whole every night. Encryption, retries and checks would be our own code |
| C. Copies of the whole server | A snapshot from the hosting company | No code | No restore of one project, usually kept at the same company, and Plesk and Coolify come along |

## How it works

### What is backed up

| What | How |
|---|---|
| Managed Postgres, MySQL, MariaDB | Their own dump tool, as today |
| Managed Redis | It is told to save, then its file is copied |
| A database inside an app | Recognised by its image, and dumped the same way. The panel shows what it found |
| Files of an app | Its volumes, read only, while the app runs. An app that can't stand that may be paused for the copy |
| The panel itself | Its database, its settings and the files of its apps, every night |

Previews are not backed up. If a database inside an app isn't recognised, the panel says "Copied as files, may not restore" and doesn't show it as safe.

### Two places

1. The backup is written on the server first.
2. It is copied to the storage elsewhere. The two results are shown apart. If the storage doesn't answer, the panel tries again every hour.
3. Each place drops its own old backups by its own number of days. A backup made by hand stays off the server for 30 days, or longer if chosen.

If a backup would leave less than 20 GB free on the server, it goes straight to the storage elsewhere, and the panel says why there is no copy here. A full disk would stop every app.

Backups run one after another, with little processor and disk use. A time that was missed because the panel was down is caught up when it is back.

### Encryption and keys

- Everything is encrypted on the server, in both places. The storage company can't read it.
- Each team has its own store with its own key, so one team's data can be removed or handed over alone.
- The panel's backup holds all of those keys. It opens with one **recovery key**, shown once to the owner when backups are set up. The owner keeps it outside the server. The panel asks for it again before backups count as ready, so that it was really written down.

**If the server and the recovery key are both lost, the backups can't be opened by anybody.**

### Protection from deletion

Whoever takes over the server also has the key to the storage. So the storage must keep what is deleted or overwritten for 30 more days, and the server's key may not change that rule. The panel checks the rule when storage is connected and once a day, and refuses to call the storage protected without it.

**Recommended storage: Backblaze B2, in its Amsterdam region**, with old versions kept for 30 days and a key that may not delete them. Prices and features were read from the companies' own pages on 2026-12-23, without VAT.

| | Price | Protection from deletion | Fits? |
|---|---|---|---|
| **Backblaze B2** (recommended) | $6.95 per TB a month, no minimum | Old versions are kept. A key can be made without the right to delete them | Yes. The region is chosen when the account is opened and can't be changed |
| Hetzner Object Storage | From €6.49 a month, 1 TB included | Old versions are kept, but the key's rights need a separate project and a policy | Second choice: a server that is at Hetzner too would leave both copies with one company |
| Cloudflare R2 | $18.50 per TB a month, 10 GB free | No old versions. Its lock counts from the upload, so older backups would not be protected | No |
| Hetzner Storage Box | €3.20 a month for 1 TB | Snapshots only | No |

At that price, 100 GB in Backblaze costs about $0.70 a month. What was deleted counts for its 30 extra days too.

**Not proven yet:** that restic can tidy up with a key that can't really delete. The first thing built is a test of exactly that on a real bucket: tidy up, try to destroy a backup with the server's key, then bring it back. If it fails, we come back to this choice before building more.

### Proof that a restore works

Once a week the newest backup **from off the server** is restored for each database and each app's files, into a place without network that is deleted afterwards:

- **Database:** it restores without an error and has the tables that the backup listed.
- **Files:** the number and size of the files match the backup.

The result is shown as "Last proven". A backup that is much smaller than the one before is marked "Check this".

### When something fails

A failed or missed backup, a copy that is a day late, and a failed proof are shown in the project and to platform admins. They also go to the team's webhooks as new events. The panel can't send mail to people yet; that comes with alerts, the next feature on the list.

### Losing the whole server

A written page and a script bring the panel back on an empty server, with only the recovery key and the storage's address and key. Then the script brings back each team's databases, files and apps. The page is tested by doing it once on another machine before this counts as finished.

### Deleting

Deleting a database or an app removes its backups on the server. Those off the server stay until their days are over, and a platform admin can bring them back. The panel says so before deleting. When somebody asks for their data to be erased, an admin can delete at once, but the storage's own protection still holds it for up to 30 days.

### Who may do what

Members see backups. Owners and admins change the schedule, back up now and restore. Only platform admins connect the storage and see the panel's own backup. API keys can do what their person can. The CLI gets the same: `tetra backup list|now|restore|schedule|status`. AI agents may look and start a backup, but not restore.

### Plugin

A new plugin, **Backups**. It takes over the Backups section that belongs to Databases today. When it is off, no backups are made, and the panel warns about that before switching it off. The panel's own backup doesn't depend on it.

## Order of building

Each step is useful alone.

1. **The panel and the apps' data**, in both places, with restore. This covers the data that exists today.
2. **Managed databases** move to the same backups, with restore into a copy.
3. **Weekly proof**, and the tested page for losing the whole server.

The Migration Center keeps its own backups as approved. Apps it brings over are included here from their first night in Tetra.

## Not included

- **Mailboxes.** Mail is not safe after this when the mail server is on the same machine. It needs its own design, and I suggest it as the next step.
- Plesk sites and apps still in Coolify.
- Buckets of the Storage plugin.
- Going back to any minute (point-in-time restore).
- Storage that a team brings itself.
- Charging for backup space.

## Your decisions

1. The design as a whole.
2. The storage company: Backblaze B2 is recommended. You open the account; I never see its password. The panel takes only the key for one bucket.
3. The days: 3 on the server and 30 off it. Teams can change them, from 1 to 7 and from 7 to 90.

## Risks

- Files copied while an app writes to them can be slightly out of step with its database. The weekly proof finds a broken database, but not that.
- A first copy of many large apps can reach the 20 GB line, so large apps may have copies only off the server at first.
- The storage costs money every month, and grows with the apps.
- The protection lasts 30 days. A break-in that nobody notices for longer could still cost the backups.

## Left to the build plan

Names of tables and endpoints, the version of restic, how a database inside an app is recognised, and how the load is limited.
