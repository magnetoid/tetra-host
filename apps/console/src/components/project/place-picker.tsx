"use client"

import { useEffect, useId, useState } from "react"

import { Select } from "@/components/ui/select"
import type { Environment, ProjectDetail } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

export type Place = { project: string; environment: Environment }

/** Where a new service goes: a project, then one of its environments. Previews hold no services of their own. */
export function PlacePicker({
  projects,
  project: startProject,
  environments: startEnvironments,
  env,
  onChange,
}: {
  projects: { slug: string; name: string }[]
  /** Chosen already when "+ New" was opened from inside a project. */
  project?: string
  environments?: Environment[]
  env?: string
  onChange: (place: Place | null) => void
}) {
  const id = useId()
  const [project, setProject] = useState(startProject ?? "")
  const [environments, setEnvironments] = useState(() => lasting(startEnvironments ?? []))
  const [chosen, setChosen] = useState(() => pick(lasting(startEnvironments ?? []), env)?.id ?? "")
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    const environment = environments.find((e) => e.id === chosen)
    onChange(project && environment ? { project, environment } : null)
  }, [project, environments, chosen, onChange])

  async function choose(slug: string) {
    setProject(slug)
    setEnvironments([])
    setChosen("")
    setProblem(null)
    if (!slug) return
    try {
      const found = lasting((await api<ProjectDetail>(`/console/projects/${encodeURIComponent(slug)}`)).environments)
      setEnvironments(found)
      setChosen(pick(found)?.id ?? "")
    } catch (error) {
      setProblem(reasonOf(error))
    }
  }

  return (
    <>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-project`} className="font-medium">Project</label>
        <Select id={`${id}-project`} value={project} onChange={(event) => void choose(event.target.value)}>
          <option value="">Choose a project</option>
          {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
        </Select>
      </div>
      {environments.length > 0 && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-environment`} className="font-medium">Environment</label>
          <Select id={`${id}-environment`} value={chosen} onChange={(event) => setChosen(event.target.value)}>
            {environments.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </Select>
        </div>
      )}
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
    </>
  )
}

const lasting = (environments: Environment[]) => environments.filter((e) => e.kind !== "preview")
const pick = (environments: Environment[], slug?: string) =>
  environments.find((e) => e.slug === slug) ?? environments.find((e) => e.kind === "production") ?? environments[0]

/** The projects to offer, and the environments of the one "+ New" was opened from. */
export async function placesFor(
  load: <T>(path: string) => Promise<T>,
  project?: string,
): Promise<{ projects: { slug: string; name: string }[]; project?: string; environments?: Environment[] }> {
  const projects = (await load<{ slug: string; name: string }[]>("/console/projects")).map(({ slug, name }) => ({ slug, name }))
  const into = projects.find((p) => p.slug === project)?.slug
  if (!into) return { projects }
  const detail = await load<ProjectDetail>(`/console/projects/${encodeURIComponent(into)}`)
  return { projects, project: into, environments: detail.environments }
}
