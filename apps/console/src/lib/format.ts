import type { Deployment } from "@/contract/projects"

// UTC, so that the server and every browser write the same day.
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })

/** "14 Dec" */
export function formatDay(when: string | Date): string {
  return day.format(new Date(when))
}

/** "48 seconds", "2 min 5 s" */
export function formatSeconds(seconds: number): string {
  const whole = Math.round(seconds)
  if (whole < 60) return `${whole} ${whole === 1 ? "second" : "seconds"}`
  const rest = whole % 60
  return `${Math.floor(whole / 60)} min${rest ? ` ${rest} s` : ""}`
}

export const shortCommit = (commit: string) => commit.slice(0, 7)

/** What to call a version: its message, or else its commit. */
export function versionName({ message, commit }: Pick<Deployment, "message" | "commit">): string {
  return message ?? (shortCommit(commit) || "Imported version")
}
