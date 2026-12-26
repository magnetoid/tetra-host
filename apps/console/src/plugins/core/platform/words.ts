import type { BadgeTone } from "@/components/ui/badge"
import type { Staff, TeamState } from "@/contract/platform"

export const STATE: Record<TeamState, string> = {
  pending: "Waiting", active: "Active", suspended: "Suspended", rejected: "Rejected",
}
export const STATE_TONE: Record<TeamState, BadgeTone> = { pending: "warn", active: "ok", suspended: "error", rejected: "off" }
export const PROVIDER: Record<Staff["providers"][number]["status"], string> = {
  connected: "Connected", not_configured: "Not set up",
}

/** "1 app", "3 apps" */
export const counted = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
