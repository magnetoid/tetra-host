"use client"

import { useRouter } from "next/navigation"
import { useCallback, useId, useMemo, useRef, useState, type FormEvent } from "react"

import { PlacePicker, type Place } from "@/components/project/place-picker"
import { StartProblem } from "@/components/project/start-problem"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Environment } from "@/contract/projects"
import type { AppInstalled, AppTemplate } from "@/contract/templates"
import { api } from "@/lib/api-client"
import { cn } from "@/lib/cn"
import { projectLink } from "@/lib/project-link"

const matches = (template: AppTemplate, words: string) =>
  [template.name, template.description, template.category, ...template.tags].join(" ").toLowerCase().includes(words)

/** Pick a ready-made app, then name it and say where it goes. */
export function TemplatePicker({
  projects, project, environments, env, catalog,
}: {
  projects: { slug: string; name: string }[]
  project?: string
  environments?: Environment[]
  env?: string
  catalog: AppTemplate[]
}) {
  const id = useId()
  const [search, setSearch] = useState("")
  const [category, setCategory] = useState<string | null>(null)
  const [chosen, setChosen] = useState<AppTemplate | null>(null)
  const categories = useMemo(() => [...new Set(catalog.map((t) => t.category).filter(Boolean))].sort(), [catalog])
  const words = search.trim().toLowerCase()
  const shown = catalog.filter((t) => (!category || t.category === category) && (!words || matches(t, words)))

  if (chosen) {
    return (
      <InstallForm
        template={chosen} projects={projects} project={project} environments={environments} env={env}
        onBack={() => setChosen(null)}
      />
    )
  }
  return (
    <div className="grid gap-5">
      <h2 className="text-base font-semibold">App from a template</h2>
      <Input
        aria-label="Search templates" value={search} placeholder="Search templates" className="max-w-[360px]"
        onChange={(event) => setSearch(event.target.value)}
      />
      {categories.length > 1 && (
        <div className="flex flex-wrap gap-2" aria-label="Categories" role="group">
          <Button variant={category === null ? "primary" : "secondary"} aria-pressed={category === null} onClick={() => setCategory(null)}>All</Button>
          {categories.map((c) => (
            <Button key={c} variant={category === c ? "primary" : "secondary"} aria-pressed={category === c} onClick={() => setCategory(c)}>{c}</Button>
          ))}
        </div>
      )}
      {shown.length === 0 ? (
        <p className="text-muted-foreground">No template matches. Try other words.</p>
      ) : (
        <ul aria-label="Templates" className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
          {shown.map((template) => (
            <li
              key={template.slug}
              className="relative flex items-start gap-3 rounded-xl border border-border p-3.5 has-[button:hover]:bg-muted has-[button:focus-visible]:outline-2 has-[button:focus-visible]:outline-ring"
            >
              <Logo template={template} />
              <span className="min-w-0">
                {/* The whole card answers a click; its name is what is read out. */}
                <button
                  type="button" aria-describedby={`${id}-${template.slug}`} onClick={() => setChosen(template)}
                  className="block text-left font-medium outline-none after:absolute after:inset-0 after:content-['']"
                >
                  {template.name}
                </button>
                <span id={`${id}-${template.slug}`} className="block text-[13px] text-muted-foreground">{template.description}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Logo({ template }: { template: AppTemplate }) {
  const box = "grid size-9 shrink-0 place-items-center rounded-lg bg-muted font-semibold"
  if (!template.logo) return <span aria-hidden className={box}>{template.name.slice(0, 1).toUpperCase()}</span>
  // It's decoration, so it has no text of its own.
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={`/catalog/logos/${encodeURIComponent(template.logo)}`} alt="" loading="lazy" className={cn(box, "object-contain p-1")} />
}

function InstallForm({
  template, projects, project, environments, env, onBack,
}: {
  template: AppTemplate
  projects: { slug: string; name: string }[]
  project?: string
  environments?: Environment[]
  env?: string
  onBack: () => void
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [place, setPlace] = useState<Place | null>(null)
  const [name, setName] = useState(template.slug)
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
        body: { slug: template.slug, name: name.trim(), domain: address.trim() || null, environment_id: place.environment.id },
      })
      return router.push(projectLink(place.project, "overview", { env: place.environment.slug }))
    } catch (error) {
      setProblem(error)
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={install} className="grid max-w-[560px] gap-[18px]">
      <div className="flex items-center gap-3">
        <Logo template={template} />
        <h2 className="mr-auto text-base font-semibold">{template.name}</h2>
        <Button onClick={onBack}>Other templates</Button>
      </div>
      <p className="text-muted-foreground">{template.description}</p>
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
