/** Shapes of `/backups` and `/admin/backups` in the backend (`app/modules/backups`), and the sample here. */

export type Backup = {
  id: string
  /** The name of the app's stack, which is what has to be typed to restore it. */
  app: string
  item: string
  label: string
  /** "files", "panel", "mail", or the kind of database. */
  kind: string
  trigger: string
  status: "waiting" | "running" | "ok" | "error"
  error: string
  note: string
  size_bytes: number
  here: boolean
  here_until: string | null
  away: boolean
  away_until: string | null
  /** Of the copy off the server. Empty when there is no storage. */
  away_status: "" | "waiting" | "running" | "ok" | "error"
  away_error: string
  /** Much smaller than the one before. */
  suspicious: boolean
  /** Of the last restore from it. Empty when there was none. */
  restore_status: "" | "running" | "ok" | "error"
  restore_error: string
  restored_at: string | null
  created_at: string
  finished_at: string | null
}

export type BackupPlan = { time: string; days_here: number; days_away: number; paused_apps: string[] }

export type BackupItem = { key: string; kind: string; label: string; last: Backup | null }

export type BackupApp = { app: string; name: string; paused: boolean; items: BackupItem[] }

export type ProjectBackups = {
  /** False until a platform admin has set backups up. */
  ready: boolean
  has_storage: boolean
  plan: BackupPlan
  apps: BackupApp[]
  problem: string
}

export type BackupStorage = {
  connected: boolean
  bucket: string
  key_id: string
  /** What is deleted there stays for 30 more days, and the panel's key can't change that. */
  protected: boolean
  problem: string
  checked_at: string | null
}

export type TeamBackups = {
  team: string
  last_at: string | null
  failed: number
  late: number
  here_bytes: number
  away_bytes: number
}

/** Of all mail, the newest first. `found` is null when Docker didn't answer. */
export type MailServerBackups = { found: boolean | null; problem: string; every_hours: number; backups: Backup[] }

export type AdminBackups = {
  recovery_key_made: boolean
  recovery_key_confirmed_at: string | null
  storage: BackupStorage
  teams: TeamBackups[]
  /** The panel's own, the newest first. */
  panel: Backup[]
  mail: MailServerBackups
  free_bytes: number
  keep_free_bytes: number
}
