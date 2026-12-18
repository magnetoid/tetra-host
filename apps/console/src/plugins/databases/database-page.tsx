import { NotAvailable } from "@/components/shell/not-available"
import { KeepRefreshing } from "@/components/project/use-refresh-while"
import type { Database, DatabaseBackup } from "@/contract/databases"
import { api } from "@/lib/api-server"
import { projectLink } from "@/lib/project-link"

import type { ServicePageProps } from "../registry"
import { BackupList } from "./backup-list"
import { ConnectionDetails } from "./connection-details"
import { DatabaseActions, RemoveDatabase } from "./database-actions"
import { UseInApp } from "./use-in-app"

/** Docker's word in plain words. */
export function stateOf(status: string): string {
  if (status.startsWith("running")) return "Running"
  if (status === "starting") return "Starting"
  if (!status || status === "unknown") return "Unknown"
  return "Stopped"
}

/** A database of the project: how to reach it, its backups, and what can be done with it. */
export async function DatabasePage({ project, id }: ServicePageProps) {
  const { slug, environment } = project
  const service = project.services.find((s) => s.kind === "database" && s.ref === id)
  if (!service) {
    return (
      <NotAvailable
        what="Database not found."
        back={{ href: projectLink(slug, "overview", { env: environment.slug }), label: "Go to Overview" }}
      />
    )
  }
  const [db, backups] = await Promise.all([
    api<Database>(`/databases/${encodeURIComponent(id)}`),
    api<DatabaseBackup[]>(`/databases/${encodeURIComponent(id)}/backups`),
  ])
  // A template or imported app is never redeployed, so a variable would do nothing for it.
  const apps = project.services
    .filter((s) => s.kind === "app" && s.origin === "git")
    .map((s) => ({ name: s.name, ref: s.ref }))
  const running = backups.some((b) => b.status === "running" || b.restore_status === "running")
  return (
    <div className="grid max-w-[720px] gap-10">
      {running && <KeepRefreshing />}
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="mr-auto min-w-0">
          <h2 className="truncate text-xl font-semibold">{db.name}</h2>
          <p className="text-muted-foreground">
            <span>{`${db.engine_label} ${db.version}`}</span>
            <span aria-hidden> · </span>
            <span>{stateOf(db.status)}</span>
          </p>
        </div>
        <DatabaseActions id={db.id} name={db.name} />
      </header>
      <ConnectionDetails id={db.id} />
      {apps.length > 0 && <UseInApp id={db.id} apps={apps} />}
      <BackupList id={db.id} name={db.name} engine={db.engine_label} supported={db.supports_backup} backups={backups} />
      <RemoveDatabase project={slug} env={environment.slug} serviceId={service.id} name={db.name} />
    </div>
  )
}
