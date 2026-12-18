import type { Role } from "@/contract/plugins"

/** Owners and admins change mail. Members look. The server has the last word. */
export const canManage = (role: Role) => role !== "member"

/** "12 GB", "1.5 GB", from megabytes. */
export const gb = (mb: number) => `${Number((mb / 1024).toFixed(1))} GB`

/** How big a new mailbox is at first, in GB: 3, or what the plan has left if that is less. */
export function firstSize(usage: { storage_mb_used: number; storage_mb_limit: number; unlimited: boolean }): number {
  if (usage.unlimited) return 3
  const left = Math.max(0, usage.storage_mb_limit - usage.storage_mb_used) / 1024
  return Math.min(3, Math.floor(left * 10) / 10)
}
