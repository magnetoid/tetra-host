import type { Staff, TeamState } from "@/contract/platform"

export const STATE: Record<TeamState, string> = {
  pending: "Waiting", active: "Active", suspended: "Suspended", rejected: "Rejected",
}
export const PROVIDER: Record<Staff["providers"][number]["status"], string> = {
  connected: "Connected", not_configured: "Not set up",
}
