import { unstable_rethrow } from "next/navigation"

import { Alert } from "@/components/ui/alert"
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
    <Alert tone="warn" live="status" title="Visitors can't reach apps on this server right now." className="mb-6">
      {routing.reason}
    </Alert>
  )
}
