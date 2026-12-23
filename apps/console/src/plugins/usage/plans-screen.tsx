import type { Plan } from "@/contract/usage"
import { api } from "@/lib/api-server"

import { PlansManager } from "./plans-manager"

/** For platform admins: what teams can be on. */
export async function PlansScreen() {
  const plans = await api<Plan[]>("/plans?include_archived=true")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Plans</h2>
      <p className="mb-5 text-muted-foreground">
        What teams get, and what it costs. A team can't go over its limits for apps and mail. The other limits are only shown to it.
      </p>
      <PlansManager plans={plans} />
    </section>
  )
}
