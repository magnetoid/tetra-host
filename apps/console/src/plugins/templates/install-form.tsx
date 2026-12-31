"use client"

import Link from "next/link"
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
  slug, startName, projects, project, environments, env,
}: {
  /** The template of the kind that is chosen. */
  slug: string
  startName: string
  projects: { slug: string; name: string }[]
  project?: string
  environments?: Environment[]
  env?: string
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [place, setPlace] = useState<Place | null>(null)
  const [name, setName] = useState(startName)
  const [address, setAddress] = useState("")
  const [problem, setProblem] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const placeChanged = useCallback((next: Place | null) => setPlace(next), [])

  async function install(event: FormEvent) {
    event.preventDefault()
    if (!place || sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      await api<AppInstalled>("/apps/install", {
        method: "POST",
        body: { slug, name: name.trim(), domain: address.trim() || null, environment_id: place.environment.id },
      })
      return router.push(projectLink(place.project, "overview", { env: place.environment.slug }))
    } catch (error) {
      setProblem(error)
    }
    sending.current = false
    setBusy(false)
  }

  if (!projects.length) {
    return (
      <div className="grid max-w-[560px] justify-items-start gap-3">
        <p className="text-muted-foreground">An app belongs to a project, and your team has none yet.</p>
        <Button asChild variant="primary"><Link href="/new/project">Add your first project</Link></Button>
      </div>
    )
  }

  return (
    <form noValidate onSubmit={install} className="grid max-w-[560px] gap-[18px]">
      <PlacePicker projects={projects} project={project} environments={environments} env={env} fixed={Boolean(project)} onChange={placeChanged} />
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
      {problem !== null && <StartProblem error={problem} place={place} />}
      <div>
        <Button type="submit" variant="primary" disabled={busy || !place || !name.trim()}>Install</Button>
      </div>
    </form>
  )
}
