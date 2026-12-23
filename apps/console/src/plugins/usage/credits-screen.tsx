import type { TeamCredit } from "@/contract/usage"
import { allPages } from "@/lib/all-pages"

import { CreditsManager } from "./credits-manager"

/** For platform admins: what each team paid ahead for AI. */
export async function CreditsScreen() {
  const teams = await allPages<TeamCredit>("/billing/credits/overview")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">AI credits</h2>
      <p className="mb-5 text-muted-foreground">
        Credit each team has paid for, and what it used in the last 30 days. Add credit after a team has paid.
      </p>
      {teams.length === 0 ? (
        <p className="text-muted-foreground">No team has AI credit yet. Teams appear here once they exist.</p>
      ) : (
        <CreditsManager teams={teams} />
      )}
    </section>
  )
}
