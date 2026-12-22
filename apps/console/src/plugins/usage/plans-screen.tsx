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
        What a team gets and what it costs. Apps and mail stop at the limit. The rest is shown to the team.
      </p>
      <PlansManager plans={plans} />
    </section>
  )
}
