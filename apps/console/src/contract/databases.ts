/** Shapes of `/databases/*` in the backend (`app/modules/databases`), and the sample here. */

export type ScheduledDatabase = {
  id: string
  name: string
  supports_backup: boolean
  last_backup_at: string | null
  /** Of the newest backup: running, ok or error. Empty when there is none. */
  last_status: string
}

/** When the databases of one environment are backed up, and for how many days. */
export type BackupSchedule = { time: string; days: number; databases: ScheduledDatabase[] }

export type DatabaseEngine = {
  key: string
  label: string
  versions: string[]
  default_version: string
  supports_backup: boolean
}

export type Database = {
  id: string
  name: string
  engine: string
  engine_label: string
  version: string
  /** Docker's word, such as "running(1)" or "exited(1)". "unknown" when it couldn't be asked. */
  status: string
  host: string
  port: number
  supports_backup: boolean
  backup_cron: string
  backup_keep: number
  created_at: string
}

/** Only fetched when someone asks for it. */
export type DatabaseConnection = { host: string; port: number; user: string; database: string; password: string; url: string }

export type DatabaseBackup = {
  id: string
  status: "running" | "ok" | "error"
  trigger: string
  size_bytes: number
  error: string
  /** Of the last restore from it: empty (never), running, ok or error. */
  restore_status: string
  restore_error: string
  restored_at: string | null
  created_at: string
  finished_at: string | null
}

export type DatabaseAction = { message: string }
