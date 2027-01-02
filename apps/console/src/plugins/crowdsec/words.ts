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
