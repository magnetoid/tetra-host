import type { CloudflareAccount, CloudflareAccounts } from "@/contract/domains"

import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"

/** The sample's own domains are all in use, so switching an account off leaves them where they are. */
export const sampleCloudflareAccounts = (): CloudflareAccount[] => [
  { id: "cf-harbor", name: "Harbor Cafe", domains: 1, in_use: 1, on: true },
  { id: "cf-northlight", name: "Northlight Studio", domains: 14, in_use: 4, on: true },
  { id: "cf-old", name: "Old agency", domains: 23, in_use: 0, on: false },
]

export function cloudflareAccounts(store: Store, method: string, parts: string[], data: Record<string, unknown>): Answer | null {
  const [area, what, list, id] = parts
  if (area !== "admin" || what !== "cloudflare" || list !== "accounts") return null
  const answer = () => ok({ configured: true, accounts: store.cloudflareAccounts } satisfies CloudflareAccounts)
  if (method === "GET" && !id) return answer()
  if (method !== "PUT" || !id) return null
  const account = store.cloudflareAccounts.find((a) => a.id === id)
  if (!account) return refuse(404, "Cloudflare doesn't show an account like that.")
  account.on = data.on === true
  return answer()
}
