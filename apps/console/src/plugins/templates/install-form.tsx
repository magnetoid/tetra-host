"use client"

import { useRouter } from "next/navigation"
import { useCallback, useId, useRef, useState, type FormEvent } from "react"

import { PlacePicker, type Place } from "@/components/project/place-picker"
import { StartProblem } from "@/components/project/start-problem"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Environment } from "@/contract/projects"
import type { AppInstalled } from "@/contract/templates"
import { api } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** Name the app and say where it goes. */
export function InstallForm({
  slug, startName, title, projects, project, environments, env,
}: {
  /** The template of the kind that is chosen. */
  slug: string
  startName: string
  /** What the app is called. A new project for it starts with the same name. */
  title: string
  projects: { slug: string; name: string }[]
  project?: string
  environments?: Environment[]
  env?: string
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [place, setPlace] = useState<Place | null>(null)
  const [making, setMaking] = useState(!projects.length)
  const [newProject, setNewProject] = useState(title)
  const [name, setName] = useState(startName)
  const [address, setAddress] = useState("")
  const [problem, setProblem] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const placeChanged = useCallback((next: Place | null) => setPlace(next), [])

  async function install(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    const where = making ? { new_project: newProject.trim() } : place && { environment_id: place.environment.id }
    if (!where) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const { placed_in } = await api<AppInstalled>("/apps/install", {
        method: "POST",
        body: { slug, name: name.trim(), domain: address.trim() || null, ...where },
      })
      return router.push(place && !making ? projectLink(place.project, "overview", { env: place.environment.slug }) : projectLink(placed_in, "overview"))
    } catch (error) {
      setProblem(error)
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={install} className="grid gap-[18px]">
      {projects.length > 0 && (
        <PlacePicker
          projects={projects} project={project} environments={environments} env={env} fixed={Boolean(project)}
          onChange={placeChanged} onNew={setMaking}
        />
      )}
      {making && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-project`} className="font-medium">Name of the new project</label>
          <Input id={`${id}-project`} value={newProject} autoComplete="off" maxLength={120} onChange={(event) => setNewProject(event.target.value)} />
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input id={`${id}-name`} value={name} autoComplete="off" spellCheck={false} onChange={(event) => setName(event.target.value)} />
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-address`} className="font-medium">Address (optional)</label>
        <Input
          id={`${id}-address`} value={address} autoComplete="off" spellCheck={false} placeholder="blog.example.com"
          aria-describedby={`${id}-address-help`} onChange={(event) => setAddress(event.target.value)}
        />
        <p id={`${id}-address-help`} className="text-[13px] text-muted-foreground">You can add one later in Domains.</p>
      </div>
      {problem !== null && <StartProblem error={problem} place={making ? null : place} newProject={making} />}
      <div>
        <Button type="submit" variant="primary" disabled={busy || !(making ? newProject.trim() : place) || !name.trim()}>Install</Button>
      </div>
    </form>
  )
}
