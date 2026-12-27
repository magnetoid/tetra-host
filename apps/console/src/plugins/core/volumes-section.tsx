import type { Mount, Volumes } from "@/contract/volumes"
import { api } from "@/lib/api-server"

import type { AppScreenProps } from "../registry"
import { VolumesEditor } from "./volumes-editor"

function what(mount: Mount): string {
  if (mount.type === "volume") return mount.name || "A volume without a name"
  const kind = mount.type === "tmpfs" ? "Kept in memory, lost on restart" : "A file from the server"
  return mount.readOnly ? `${kind}, read only` : kind
}

function MountTable({ caption, mounts }: { caption: string; mounts: Mount[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-left">
        <caption className="sr-only">{caption}</caption>
        <thead className="text-[13px] text-muted-foreground">
          <tr>
            <th scope="col" className="px-3.5 py-2 font-normal">Folder in the app</th>
            <th scope="col" className="px-3.5 py-2 font-normal">Kept in</th>
            <th scope="col" className="px-3.5 py-2 font-normal">Container</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border border-t border-border">
          {mounts.map((mount) => (
            <tr key={`${mount.service} ${mount.destination}`}>
              <td className="px-3.5 py-2.5 font-mono text-[12px] wrap-anywhere">{mount.destination}</td>
              <td className="px-3.5 py-2.5 wrap-anywhere">{what(mount)}</td>
              <td className="px-3.5 py-2.5 text-muted-foreground">{mount.service}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** What the version has besides the folders that are listed: a file of the server, a volume its image asks for. */
function besides({ mounts, volumes, project }: Volumes): Mount[] {
  const listed = new Set(volumes.map((v) => `${project}_${v.name}`))
  return mounts.filter((m) => m.type !== "volume" || !listed.has(m.name))
}

/** Where an app keeps data that outlives a restart. Only an app from Git chooses its folders here. */
export async function VolumesSection({ project, app }: AppScreenProps) {
  const query = new URLSearchParams({ env: project.environment.slug, app })
  const seen = await api<Volumes>(`/console/projects/${encodeURIComponent(project.slug)}/volumes?${query}`)
  const others = besides(seen)
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Volumes</h2>
      {seen.note ? (
        <p className="text-muted-foreground">{seen.note}</p>
      ) : seen.fromGit ? (
        <>
          <VolumesEditor project={project.slug} env={project.environment.slug} seen={seen} />
          {others.length > 0 && (
            <>
              <h3 className="mt-8 mb-2 font-medium">What else the running version has</h3>
              <MountTable caption={`What else ${seen.app} has`} mounts={others} />
            </>
          )}
        </>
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
          <MountTable caption={`Volumes of ${seen.app}`} mounts={seen.mounts} />
        </>
      )}
    </section>
  )
}
