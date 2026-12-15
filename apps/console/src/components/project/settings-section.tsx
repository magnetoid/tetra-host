import type { ReactNode } from "react"

import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"

import { SettingsForm, type Field } from "./settings-form"

/** One section of a project's settings, filled with its current values. `app` for settings of one app. */
export async function SettingsSection({
  title,
  project,
  section,
  fields,
  app,
  children,
}: {
  title: string
  project: ProjectDetail
  section: string
  fields: Field[]
  app?: string | null
  children?: ReactNode
}) {
  const query = app ? `?${new URLSearchParams({ app })}` : ""
  const values = await api<Record<string, string>>(
    `/console/projects/${encodeURIComponent(project.slug)}/settings/${section}${query}`,
  )
  return (
    <section>
      <h2 className="mb-[18px] text-base font-semibold">{title}</h2>
      <SettingsForm key={`${section} ${app}`} project={project.slug} section={section} fields={fields} values={values} app={app} />
      {children}
    </section>
  )
}
