import type { Deployment } from "@/contract/projects"

// UTC, so that the server and every browser write the same day.
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })

/** "14 Dec" */
export function formatDay(when: string | Date): string {
  return day.format(new Date(when))
}

/** "under 1 second", "48 seconds", "2 min 5 s" */
export function formatSeconds(seconds: number): string {
  const whole = Math.round(seconds)
  if (whole < 1) return "under 1 second"
  if (whole < 60) return `${whole} ${whole === 1 ? "second" : "seconds"}`
  const rest = whole % 60
  return `${Math.floor(whole / 60)} min${rest ? ` ${rest} s` : ""}`
}

export const shortCommit = (commit: string) => commit.slice(0, 7)

/** What to call a version: its message, or else its commit. */
export function versionName({ message, commit }: Pick<Deployment, "message" | "commit">): string {
  return message ?? (shortCommit(commit) || "Imported version")
}

export const isRunning = ({ status }: Pick<Deployment, "status">) => status === "queued" || status === "building"

/** A deployment's state in words: "Live since 14 Dec", "Rollback, 9 Dec", "Failed 1 Dec". */
export function stateOf(d: Deployment, live: boolean): string {
  if (isRunning(d)) return d.kind === "rollback" ? "Rolling back now" : "Deploying now"
  const day = formatDay(d.liveAt ?? d.createdAt)
  const words =
    d.status === "error"
      ? `failed ${day}${live ? ", still live" : ""}`
      : live ? `live since ${day}` : d.status === "cancelled" ? `cancelled ${day}` : null
  if (d.kind === "deployment") {
    const text = words ?? `deployed ${day}`
    return text[0].toUpperCase() + text.slice(1)
  }
  return `${d.kind === "rollback" ? "Rollback" : "From a preview"}, ${words ?? day}`
}

/** An answer's plain values, as the fields show them. Lists and the like aren't fields. */
export function asText(answer: Record<string, unknown>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(answer).flatMap(([k, v]) => (typeof v === "string" || typeof v === "number" ? [[k, String(v)]] : [])),
  )
}

const dayAndTime = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "UTC",
})

/** "14 Dec, 03:00", in UTC like `formatDay`. */
export function formatDayTime(when: string | Date): string {
  return dayAndTime.format(new Date(when))
}

const exactTime = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "UTC",
})

/** "14 Dec 2026, 03:00 UTC", for records that are kept. */
export function formatExactTime(when: string | Date): string {
  return `${exactTime.format(new Date(when))} UTC`
}

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" })

/** "$1,234.50" */
export function formatUsd(amount: number): string {
  return usd.format(amount)
}

/** "46 MB", "1.4 GB". */
export function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  if (bytes < 1024 ** 3) return `${Math.round(bytes / 1024 ** 2)} MB`
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`
}

/** "14 Dec", or "14:00" for the hours of the last day. */
export function pointName(date: string, period: string): string {
  if (period !== "24h") return formatDay(date)
  const at = new Date(date.includes("T") || date.endsWith("Z") ? date : `${date.replace(" ", "T")}Z`)
  return `${String(at.getUTCHours()).padStart(2, "0")}:00`
}
