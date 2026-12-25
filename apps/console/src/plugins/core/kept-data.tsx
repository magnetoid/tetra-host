import { ServiceGroup, ServiceRows } from "@/components/project/service-group"
import type { KeptData } from "@/contract/projects"
import { formatDay } from "@/lib/format"

import { DeleteKeptData } from "./delete-kept-data"

/** What removed apps left on the server, so that it can be found and deleted. */
export function KeptDataGroup({ project, kept, canDelete }: { project: string; kept: KeptData[]; canDelete: boolean }) {
  return (
    <ServiceGroup title="Removed, its data is kept">
      <ServiceRows
        rows={kept.map((k) => ({
          id: k.id, name: k.name, href: null,
          detail: `Removed ${formatDay(k.removedAt)}. The panel can't put the app back yet.`,
          menu: canDelete ? <DeleteKeptData project={project} id={k.id} name={k.name} /> : undefined,
        }))}
      />
    </ServiceGroup>
  )
}
