import { headers } from "next/headers"

import type { SsoConfig } from "@/contract/sso"
import type { Team } from "@/contract/team"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { callbackAddress, publicOrigin } from "@/lib/sso"

import { MembersManager } from "./members-manager"
import { SsoSettings } from "./sso-settings"

/** Who is in the team. Owners invite people, change roles, remove them and set up single sign-on. */
export async function MembersScreen() {
  const [people, { person, team }] = await Promise.all([api<Team>("/team"), getCapabilities()])
  const canManage = person.role === "owner" || person.role === "platform_admin"
  // Only its owners may read this.
  const sso = canManage ? await api<SsoConfig>("/sso") : null
  const origin = publicOrigin(await headers())
  return (
    <>
      <section>
        <h2 className="mb-1.5 text-base font-semibold">Members</h2>
        <p className="mb-5 text-muted-foreground">
          Owners manage who is in the team. Owners and admins change projects, domains and settings. Members look and deploy, in
          everything or only in the projects an owner gives them.
        </p>
        <MembersManager team={people} me={person.email} canManage={canManage} account={team.name} />
      </section>
      {sso && <SsoSettings config={sso} callback={callbackAddress(origin)} link={`${origin}/auth/sso/${team.slug}/login`} />}
    </>
  )
}
