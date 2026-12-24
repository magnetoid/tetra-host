import type { Backup, BackupItem, BackupPlan } from "@/contract/backups"
import { formatDayTime } from "@/lib/format"

export const isBusy = (b: Backup) =>
  b.status === "waiting" || b.status === "running" || b.restore_status === "running" ||
  (b.status === "ok" && (b.away_status === "waiting" || b.away_status === "running"))

/** Of a backup and what became of it: "24 Dec, 03:00", "Backing up now". */
export function whenOf(b: Backup | null): string {
  if (!b) return "Not backed up yet"
  if (b.restore_status === "running") return "Restoring now"
  if (b.status === "waiting") return "Waiting its turn"
  if (b.status === "running") return "Backing up now"
  if (b.status === "error") return `Failed on ${formatDayTime(b.created_at)}`
  return formatDayTime(b.created_at)
}

/** Whether there is a copy on this server. */
export function hereOf(b: Backup | null): string {
  return b?.here ? "Yes" : "No"
}

/** Whether there is a copy off the server. */
export function awayOf(b: Backup | null): string {
  if (b?.away) return "Yes"
  if (b?.status !== "ok") return "No"
  if (b.away_status === "error") return "Failed, trying again"
  if (b.away_status === "waiting" || b.away_status === "running") return "Copying"
  return "No"
}

export function planInWords({ time, days_here, days_away }: BackupPlan, hasStorage: boolean): string {
  const away = hasStorage ? ` and ${days_away} days off it` : ""
  return `Every day at ${time} UTC, kept ${days_here} days on this server${away}.`
}

/** The last backup that says how an app stands: one that failed, was never made, is under way, else the oldest. */
export function worstOf(items: BackupItem[]): Backup | null {
  const rank = (b: Backup | null) => (b?.status === "error" ? 0 : !b ? 1 : isBusy(b) ? 2 : 3)
  const [worst = null] = items.map((item) => item.last)
    .sort((a, b) => rank(a) - rank(b) || (a?.created_at ?? "").localeCompare(b?.created_at ?? ""))
  return worst
}
