import type { Backup } from "@/contract/backups"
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
