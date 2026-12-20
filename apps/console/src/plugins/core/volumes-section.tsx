import type { Mount, Volumes } from "@/contract/volumes"
import { api } from "@/lib/api-server"

import type { ProjectScreenProps } from "../registry"

function what(mount: Mount): string {
  if (mount.type === "volume") return mount.name
  const kind = mount.type === "tmpfs" ? "Kept in memory, lost on restart" : "A file from the server"
  return mount.readOnly ? `${kind}, read only` : kind
}

/** Where an app keeps data that outlives a restart. Read only for now. */
export async function VolumesSection({ project, app }: ProjectScreenProps) {
  const query = new URLSearchParams({ env: project.environment.slug, ...(app && { app }) })
  const seen = await api<Volumes>(`/console/projects/${encodeURIComponent(project.slug)}/volumes?${query}`)
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Volumes</h2>
      {seen.note ? (
        <p className="text-muted-foreground">{seen.note}</p>
      ) : seen.mounts.length === 0 ? (
        <p className="text-muted-foreground">
          {`${seen.app} keeps no data of its own: everything is lost when it restarts, except what it saves in a database.`}
        </p>
      ) : (
        <>
          <p className="mb-4 text-muted-foreground">
            Files saved in these folders stay when the app restarts or is deployed again. Deleting the app asks whether to
            delete them too.
          </p>
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-left">
              <caption className="sr-only">{`Volumes of ${seen.app}`}</caption>
              <thead className="text-[13px] text-muted-foreground">
                <tr>
                  <th scope="col" className="px-3.5 py-2 font-normal">Folder in the app</th>
                  <th scope="col" className="px-3.5 py-2 font-normal">Kept in</th>
                  <th scope="col" className="px-3.5 py-2 font-normal">Container</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border border-t border-border">
                {seen.mounts.map((mount) => (
                  <tr key={`${mount.service} ${mount.destination}`}>
                    <td className="px-3.5 py-2.5 font-mono text-[12px] wrap-anywhere">{mount.destination}</td>
                    <td className="px-3.5 py-2.5 wrap-anywhere">{what(mount)}</td>
                    <td className="px-3.5 py-2.5 text-muted-foreground">{mount.service}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
