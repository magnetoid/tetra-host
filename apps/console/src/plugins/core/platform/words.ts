import type { TeamState } from "@/contract/platform"

export const STATE: Record<TeamState, string> = {
  pending: "Waiting", active: "Active", suspended: "Suspended", rejected: "Rejected",
}
