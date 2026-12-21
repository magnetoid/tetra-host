import type { Team } from "@/contract/team"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { MembersManager } from "./members-manager"

/** Who is in the team. Owners invite people, change roles and remove them. */
export async function MembersScreen() {
  const [team, { person }] = await Promise.all([api<Team>("/team"), getCapabilities()])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Members</h2>
      <p className="mb-5 text-muted-foreground">
        Owners manage who is in the team. Owners and admins change projects, domains and settings. Members look and deploy.
      </p>
      <MembersManager team={team} me={person.email} canManage={person.role === "owner" || person.role === "platform_admin"} />
    </section>
  )
}
