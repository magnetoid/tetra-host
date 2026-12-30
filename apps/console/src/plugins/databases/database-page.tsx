import { NotAvailable } from "@/components/shell/not-available"
import { ServiceActions } from "@/components/project/service-menu"
import { wordsOf } from "@/components/project/service-state"
import { StaysCurrent } from "@/components/project/use-refresh-while"
import type { Database, DatabaseBackup } from "@/contract/databases"
import { api } from "@/lib/api-server"
import { getCapabilities, rightsIn } from "@/lib/capabilities"
import { projectLink } from "@/lib/project-link"

import type { ServicePageProps } from "../registry"
import { BackupList } from "./backup-list"
import { ConnectionDetails } from "./connection-details"
import { RemoveDatabase } from "./remove-database"
import { UseInApp } from "./use-in-app"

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
  const [capabilities, db, backups] = await Promise.all([
    getCapabilities(),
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
      <StaysCurrent busy={running || service.busy !== null} />
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="mr-auto min-w-0">
          <h2 className="truncate text-xl font-semibold">{db.name}</h2>
          <p className="text-muted-foreground">
            <span>{`${db.engine_label} ${db.version}`}</span>
            <span aria-hidden> · </span>
            <span className={service.problems.length > 0 ? "text-status-err" : undefined}>{wordsOf(service).map((w) => w.text).join(". ")}</span>
          </p>
        </div>
        <ServiceActions project={slug} env={environment.slug} service={service} rights={rightsIn(capabilities, project)} />
      </header>
      <ConnectionDetails id={db.id} />
      {apps.length > 0 && <UseInApp id={db.id} apps={apps} />}
      <BackupList id={db.id} name={db.name} engine={db.engine_label} supported={db.supports_backup} backups={backups}
        settings={projectLink(slug, "settings/schedule", { env: environment.slug })} />
      <RemoveDatabase project={slug} env={environment.slug} serviceId={service.id} name={db.name} />
    </div>
  )
}
