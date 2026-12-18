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
