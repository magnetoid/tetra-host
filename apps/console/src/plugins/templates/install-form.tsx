"use client"

import { useCallback, useRef, useState, type FormEvent } from "react"

import { PlacePicker, type Place } from "@/components/project/place-picker"
import { StartProblem } from "@/components/project/start-problem"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Environment } from "@/contract/projects"
import type { AppInstalled } from "@/contract/templates"
import { api } from "@/lib/api-client"

import type { Begun } from "./install-progress"

/** Name the app and say where it goes. */
export function InstallForm({
  slug, startName, title, projects, project, environments, env, onBegun,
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
  onBegun: (begun: Begun) => void
}) {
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
      const app = { slug, name: name.trim(), domain: address.trim() || null }
      const answer = await api<AppInstalled>("/apps/install", { method: "POST", body: { ...app, wait: false, ...where } })
      return onBegun({
        app, answer,
        ...(place && !making ? { project: place.project, env: place.environment.slug } : { project: answer.placed_in, env: "production" }),
      })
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
        <Field label="Name of the new project">
          <Input value={newProject} autoComplete="off" maxLength={120} onChange={(event) => setNewProject(event.target.value)} />
        </Field>
      )}
      <Field label="Name">
        <Input value={name} autoComplete="off" spellCheck={false} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label="Address (optional)" help="You can add one later in Domains.">
        <Input
          value={address} autoComplete="off" spellCheck={false} placeholder="blog.example.com"
          onChange={(event) => setAddress(event.target.value)}
        />
      </Field>
      {problem !== null && <StartProblem error={problem} place={making ? null : place} newProject={making} />}
      <div>
        <Button type="submit" variant="primary" disabled={busy || !(making ? newProject.trim() : place) || !name.trim()}>Install</Button>
      </div>
    </form>
  )
}
