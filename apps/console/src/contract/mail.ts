/** What the backend answers about mail. Field names as it sends them. */

/** A team's mail against its plan. Storage counts what is given to each mailbox, in MB. */
export type MailUsage = {
  mailboxes_used: number
  mailboxes_limit: number
  storage_mb_used: number
  storage_mb_limit: number
  /** The platform's own team has no limits. */
  unlimited: boolean
}

export type Mailbox = {
  username: string
  name: string
  domain: string
  quota_bytes: number
  quota_used_bytes: number
  percent_used: number
  messages: number
  active: boolean
}

export type MailAlias = { id: number; address: string; goto: string; domain: string; active: boolean }

/** One record a mail domain needs. `unknown` when DNS couldn't be read. */
export type MailRecordCheck = {
  type: string
  name: string
  wanted: string
  found: string[]
  state: "ok" | "missing" | "different"
  unknown: boolean
}

export type MailClientSettings = { imap_host: string; imap_port: number; smtp_host: string; smtp_ports: number[] }

/** Answer of `GET /mail/domains/{domain}`. */
export type MailDomainDetail = {
  domain: string
  active: boolean
  mailboxes: Mailbox[]
  aliases: MailAlias[]
  records: MailRecordCheck[]
  /** Null for somebody who was given only some projects: it is of the whole account. */
  usage: MailUsage | null
  /** Empty when there is no webmail to link to. */
  webmail_url: string
  /** Null when the platform has no mail host set. */
  client_settings: MailClientSettings | null
  /** Null when none of its mailboxes was ever backed up. */
  last_backup_at: string | null
}

/** Answer of `GET /mail/domains/{domain}/setup`. `reason` never says who has a domain. */
export type MailSetup = { allowed: boolean; reason: string }

/** One message held back as spam. `created` is in seconds. */
export type HeldMessage = { id: number; subject: string; sender: string; rcpt: string; score: number; created: number }

/** Answer of creating or changing a mailbox. `password` is set only when the panel made it: shown this once. */
export type MailboxChanged = { message: string; username: string; password: string }

/** A mailbox that isn't there any more, and is still in a backup. */
export type DeletedMailbox = { address: string; last_at: string }

/** Answer of `GET /mail/domains/{domain}/backups`. `ready` is false until a platform admin has set backups up. */
export type MailBackups = {
  ready: boolean
  has_storage: boolean
  last_at: string | null
  /** Whether the last one is off the server too. */
  last_away: boolean
  /** There should be a newer one. */
  late: boolean
  deleted: DeletedMailbox[]
}

export type MailboxBackup = { id: string; created_at: string; messages: number; bytes: number; here: boolean; away: boolean }

/** Mail that is brought back into `folder`, which is empty until mail goes into it. `messages` is null when it isn't known. */
export type MailboxRestore = {
  id: string
  folder: string
  status: "waiting" | "running" | "ok" | "error"
  error: string
  messages: number | null
  backup_at: string | null
  created_at: string
  finished_at: string | null
}

/** Answer of `GET /mail/mailboxes/{address}/backups`, each list with the newest first. */
export type MailboxBackups = Omit<MailBackups, "deleted" | "late"> & { backups: MailboxBackup[]; restores: MailboxRestore[] }

/** Answer of bringing mail back. `password` is set only when the mailbox had to be made again: shown this once. */
export type MailboxRestoreStarted = {
  restore: MailboxRestore
  password: string
  /** That it is smaller than it was, as the plan has no more left. Empty otherwise. */
  note: string
}

export type AppPassword = { id: number; name: string; active: boolean }

/** Answer of adding an app password. Its `password` is shown this once. */
export type AppPasswordMade = { app_name: string; password: string }

/** How each record fared when records were added. */
export type RecordsAdded = { dns_zone: string; dns_records: { name: string; record_type: string; status: string; detail: string }[] }

/**
 * One mail domain in `GET /console/projects/{slug}/mail`. `keptHere` when its DNS is in the team's Cloudflare.
 * `byHand` when somebody put it into the project, and it isn't there because it opens an app.
 */
export type ProjectMailDomain = {
  name: string; active: boolean; mailboxes: number; aliases: number; keptHere: boolean; byHand: boolean
}

/**
 * Answer of `GET /console/projects/{slug}/mail`. `unlinked` are the team's mail domains of no project.
 * `canSetUp` are domains that open the project's apps and have no mail yet.
 */
export type ProjectMail = { domains: ProjectMailDomain[]; unlinked: ProjectMailDomain[]; canSetUp: string[] }
