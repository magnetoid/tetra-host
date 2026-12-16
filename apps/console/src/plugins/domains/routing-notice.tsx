import { unstable_rethrow } from "next/navigation"

import type { Routing } from "@/contract/domains"
import { api } from "@/lib/api-server"

/** Says so when nobody can reach the apps, whatever their domains look like. */
export async function RoutingNotice() {
  let routing: Routing
  try {
    routing = await api<Routing>("/domains/routing")
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return null
  }
  if (routing.works !== false) return null
  return (
    <div role="status" className="mb-6 rounded-lg bg-status-warn-soft px-4 py-3 text-status-warn">
      <p className="font-medium">Visitors can't reach apps on this server right now.</p>
      {routing.reason && <p className="mt-0.5 wrap-anywhere">{routing.reason}</p>}
    </div>
  )
}
