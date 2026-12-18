import type { ServicePageProps } from "../registry"

/** A database of the project: how to reach it, its backups, and what can be done with it. */
export async function DatabasePage({ project, id }: ServicePageProps) {
  const service = project.services.find((s) => s.kind === "database" && s.ref === id)
  return <h2 className="text-xl font-semibold">{service?.name ?? "Database"}</h2>
}
