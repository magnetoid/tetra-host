import type { BadgeTone } from "@/components/ui/badge"
import { number } from "@/components/ui/totals"
import type { AttackTarget, WatchState } from "@/contract/attacks"

export const attacksWord = (count: number) => `${number.format(count)} ${count === 1 ? "attack" : "attacks"}`

export const WATCH: Record<WatchState, { name: string; tone: BadgeTone }> = {
  off: { name: "Nobody watches", tone: "off" },
  starting: { name: "Starting", tone: "live" },
  watching: { name: "Watching only", tone: "ok" },
  stopped: { name: "Nobody watches now", tone: "error" },
}

/** What it means, for somebody who never heard of it. One that CrowdSec adds later has none. */
export const MEANS: Record<string, string> = {
  "Looking for holes": "Asked for many pages that don't exist, hoping to find a weak one.",
  "Trying known holes": "Used a weakness that is publicly known. Newest versions of apps don't have it.",
  "Looking for back doors": "Asked for files that other attackers leave behind.",
  "Looking for secret files": "Asked for files with passwords and keys.",
  "Reaching for the server's files": "Tried to leave the app's folder.",
  "Looking for admin pages": "Asked for pages where a server is managed.",
  "Looking for WordPress": "Asked for WordPress's pages, to attack them next.",
  "Guessing passwords": "Tried many passwords on a sign-in page.",
  "Breaking into the database": "Put commands for a database into addresses and forms.",
  "Planting scripts": "Put code into addresses and forms, for visitors to run.",
  "Known attack tools": "Came with a program that is made for attacks.",
  "Using the server as a proxy": "Tried to reach other sites through this server.",
  "Copying the whole site": "Opened page after page, much faster than a person.",
}

/** What the app answered to one request. */
export function answerWord(status: string): string {
  if (status === "404" || status === "410") return "nothing there"
  if (/^2/.test(status)) return "answered"
  if (/^3/.test(status)) return "sent elsewhere"
  if (/^4/.test(status)) return "refused"
  return /^5/.test(status) ? "the app failed" : ""
}

/** What was attacked, in the words of whoever looks: their own project, or an address and whose it is. */
export function targetName({ projectName, app, host }: AttackTarget): string {
  if (!projectName) return app || host || "The server"
  return app && app.toLowerCase() !== projectName.toLowerCase() ? `${projectName}, ${app}` : projectName
}

/** The list of attacks at an address. `show` is the tab's. */
export function attacksLink(chosen: Record<string, string | undefined>): string {
  const query = new URLSearchParams({ show: "attacks" })
  for (const [key, value] of Object.entries(chosen)) if (value) query.set(key, value)
  return `/security?${query}`
}
