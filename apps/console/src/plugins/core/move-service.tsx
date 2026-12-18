"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useCallback, useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { PlacePicker, type Place } from "@/components/project/place-picker"
import { Button } from "@/components/ui/button"
import { Select } from "@/components/ui/select"
import type { ProjectDetail } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { ApiError } from "@/lib/errors"
import { projectLink } from "@/lib/project-link"

type Blocked = { reason: string; variables: string[] }

/** Into another environment or project. Refused while a `${{…}}` variable ties it to where it is. */
export function MoveService({ project, projects }: { project: ProjectDetail; projects: { slug: string; name: string }[] }) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const { slug, environment, services, mainApp } = project
  const [picked, setService] = useState(services[0]?.id ?? "")
  // After a move the one moved is gone from the list.
  const service = services.some((s) => s.id === picked) ? picked : (services[0]?.id ?? "")
  const [place, setPlace] = useState<Place | null>(null)
  const [blocked, setBlocked] = useState<Blocked | null>(null)
  const [busy, setBusy] = useState(false)
  const placeChanged = useCallback((next: Place | null) => { setPlace(next); setBlocked(null) }, [])
  const here = place?.environment.id === environment.id
  const moving = services.find((s) => s.id === service)

  async function move(event: FormEvent) {
    event.preventDefault()
    if (!place || !moving || here || sending.current) return
    sending.current = true
    setBusy(true)
    setBlocked(null)
    try {
      await api(
        `/console/projects/${encodeURIComponent(slug)}/services/${encodeURIComponent(moving.id)}/move?${new URLSearchParams({ env: environment.slug })}`,
        { method: "POST", body: { environment: place.environment.id } },
      )
      const to = projects.find((p) => p.slug === place.project)?.name ?? place.project
      toast(`${moving.name} is in ${to}, ${place.environment.name} now.`)
      router.refresh()
    } catch (error) {
      const variables = error instanceof ApiError ? (error.body as { variables?: string[] } | null)?.variables : undefined
      if (variables) setBlocked({ reason: reasonOf(error), variables })
      else toast.error(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }

  if (services.length === 0) return null
  return (
    <section aria-labelledby={`${id}-title`} className="mt-8 max-w-[560px] border-t border-border pt-5">
      <h2 id={`${id}-title`} className="text-base font-semibold">Move a service</h2>
      <p className="mt-1 mb-3 text-muted-foreground">To another environment or project. Its data and addresses go with it.</p>
      <form noValidate onSubmit={move} className="grid gap-[18px]">
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-service`} className="font-medium">Service</label>
          <Select id={`${id}-service`} value={service} onChange={(event) => { setService(event.target.value); setBlocked(null) }}>
            {services.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
        </div>
        <PlacePicker projects={projects} project={slug} environments={project.environments} env={environment.slug} onChange={placeChanged} />
        {blocked && (
          <div role="alert">
            <p>{blocked.reason}</p>
            <ul className="mt-1 flex flex-wrap gap-x-4">
              {blocked.variables.map((variable) => (
                <li key={variable} className="min-w-0 wrap-anywhere">
                  <Link
                    href={projectLink(slug, "variables", { env: environment.slug, app: variable.split(" ")[0], mainApp })}
                    className="text-link hover:underline"
                  >
                    {variable}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div>
          <Button type="submit" disabled={busy || !place || here}>Move</Button>
        </div>
      </form>
    </section>
  )
}
