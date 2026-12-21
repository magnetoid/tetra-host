import { SettingsForm } from "@/components/project/settings-form"
import type { TeamInfo } from "@/contract/team"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

/** The team's name. Its address stays when the name changes. */
export async function TeamGeneral() {
  const [team, { person }] = await Promise.all([api<TeamInfo>("/console/team"), getCapabilities()])
  return (
    <section>
      <h2 className="mb-[18px] text-base font-semibold">General</h2>
      {person.role === "member" ? (
        <dl className="grid gap-1">
          <dt className="text-muted-foreground">Team name</dt>
          <dd>{team.name}</dd>
        </dl>
      ) : (
        <SettingsForm path="/console/team" fields={[{ name: "name", label: "Team name" }]} values={{ name: team.name }} />
      )}
    </section>
  )
}
