import type { ReactNode } from "react"

import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"

import { Later } from "@/components/shell/later"
import { NotBuiltError } from "@/lib/errors"

import { SettingsForm, type Field } from "./settings-form"

/** One section of a project's settings, filled with its current values. `app` for settings of one app. */
export async function SettingsSection({
  title,
  project,
  section,
  fields,
  app,
  classic,
  children,
  after,
}: {
  title: string
  project: ProjectDetail
  section: string
  /** Can depend on what is saved now. */
  fields: Field[] | ((values: Record<string, string>) => Field[])
  app?: string | null
  /** See `Later`. */
  classic?: string
  children?: ReactNode
  /** What comes under the form, from what is saved now. */
  after?: (values: Record<string, string>) => ReactNode
}) {
  const path = `/console/projects/${encodeURIComponent(project.slug)}/settings/${section}?${new URLSearchParams({
    env: project.environment.slug, ...(app && { app }),
  })}`
  let values: Record<string, string>
  try {
    values = await api<Record<string, string>>(path)
  } catch (error) {
    if (error instanceof NotBuiltError) return <Later title={title} text="Comes when this plugin moves to the new panel." classic={classic} />
    throw error
  }
  return (
    <section>
      <h2 className="mb-[18px] text-base font-semibold">{title}</h2>
      <SettingsForm
        key={path}
        path={path}
        fields={typeof fields === "function" ? fields(values) : fields}
        values={values}
      />
      {after?.(values)}
      {children}
    </section>
  )
}
