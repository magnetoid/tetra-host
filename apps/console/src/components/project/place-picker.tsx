"use client"

import { useEffect, useId, useRef, useState } from "react"

import { Select } from "@/components/ui/select"
import type { Environment, ProjectDetail } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

import { lasting, pick } from "./environment-options"

/** Chosen instead of a project. No project has such an address. */
const NEW = "+new"

export type Place = { project: string; environment: Environment }

/** Where a new service goes: a project, then one of its environments. Previews hold no services of their own. */
export function PlacePicker({
  projects,
  project: startProject,
  environments: startEnvironments,
  env,
  fixed = false,
  onChange,
  onNew,
}: {
  projects: { slug: string; name: string }[]
  /** Chosen already when "+ New" was opened from inside a project. */
  project?: string
  environments?: Environment[]
  env?: string
  /** Started from inside that project, so the place is said instead of asked for. */
  fixed?: boolean
  onChange: (place: Place | null) => void
  /** Also offers a new project, and says whether that is chosen. Its name is asked for by whoever makes it. */
  onNew?: (chosen: boolean) => void
}) {
  const id = useId()
  const [project, setProject] = useState(startProject ?? "")
  const [environments, setEnvironments] = useState(() => lasting(startEnvironments ?? []))
  const [chosen, setChosen] = useState(() => pick(lasting(startEnvironments ?? []), env)?.id ?? "")
  const [problem, setProblem] = useState<string | null>(null)
  // Answers can come in another order than they were asked for.
  const latest = useRef(project)

  useEffect(() => {
    const environment = environments.find((e) => e.id === chosen)
    onChange(project && environment ? { project, environment } : null)
  }, [project, environments, chosen, onChange])

  async function choose(slug: string) {
    latest.current = slug
    setProject(slug)
    setEnvironments([])
    setChosen("")
    setProblem(null)
    onNew?.(slug === NEW)
    if (!slug || slug === NEW) return
    try {
      const found = lasting((await api<ProjectDetail>(`/console/projects/${encodeURIComponent(slug)}`)).environments)
      if (latest.current !== slug) return
      setEnvironments(found)
      setChosen(pick(found)?.id ?? "")
    } catch (error) {
      if (latest.current === slug) setProblem(reasonOf(error))
    }
  }

  if (fixed && project && chosen) {
    return <PlaceText project={projects.find((p) => p.slug === project)?.name} environment={environments.find((e) => e.id === chosen)?.name} />
  }
  return (
    <>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-project`} className="font-medium">Project</label>
        <Select id={`${id}-project`} value={project} onChange={(event) => void choose(event.target.value)}>
          <option value="">Choose a project</option>
          {onNew && <option value={NEW}>New project</option>}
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

/** Where a new service goes, when that isn't a question. */
export function PlaceText({ project, environment }: { project?: string; environment?: string }) {
  return <p className="text-muted-foreground wrap-anywhere">{`Goes to ${[project, environment].filter(Boolean).join(", ")}.`}</p>
}
