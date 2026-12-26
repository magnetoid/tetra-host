"use client"

import { useRouter } from "next/navigation"
import { useCallback, useId, useRef, useState, type FormEvent } from "react"

import { PlacePicker, type Place } from "@/components/project/place-picker"
import { StartProblem } from "@/components/project/start-problem"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { Database, DatabaseEngine } from "@/contract/databases"
import type { Environment } from "@/contract/projects"
import { api } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** The backend's rule, said before sending. */
const NAME = /^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,31}$/

export function NewDatabaseForm({
  projects, project, environments, env, engines,
}: {
  projects: { slug: string; name: string }[]
  project?: string
  environments?: Environment[]
  env?: string
  engines: DatabaseEngine[]
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [place, setPlace] = useState<Place | null>(null)
  const [name, setName] = useState("")
  const [engine, setEngine] = useState(engines[0]?.key ?? "")
  const [version, setVersion] = useState(engines[0]?.default_version ?? "")
  const [problem, setProblem] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const offered = engines.find((e) => e.key === engine)
  const nameIsBad = name !== "" && !NAME.test(name)

  const placeChanged = useCallback((next: Place | null) => setPlace(next), [])

  function pickEngine(key: string) {
    setEngine(key)
    setVersion(engines.find((e) => e.key === key)?.default_version ?? "")
  }

  async function create(event: FormEvent) {
    event.preventDefault()
    if (!place || !NAME.test(name) || sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const made = await api<Database>("/databases", {
        method: "POST",
        body: { name, engine, version, environment_id: place.environment.id },
      })
      // Stays busy until its page is there.
      return router.push(
        projectLink(place.project, `databases/${encodeURIComponent(made.id)}`, { env: place.environment.slug }),
      )
    } catch (error) {
      setProblem(error)
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={create} className="grid max-w-[560px] gap-[18px]">
      <h2 className="text-base font-semibold">Database</h2>
      <PlacePicker projects={projects} project={project} environments={environments} env={env} fixed={Boolean(project)} onChange={placeChanged} />
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input
          id={`${id}-name`} value={name} autoComplete="off" spellCheck={false} placeholder="orders"
          aria-describedby={`${id}-name-help`} aria-invalid={nameIsBad}
          onChange={(event) => setName(event.target.value.toLowerCase())}
        />
        <p id={`${id}-name-help`} className={nameIsBad ? "text-[13px] text-status-err" : "text-[13px] text-muted-foreground"}>
          {nameIsBad
            ? "Use 3 to 32 lowercase letters, digits and single dashes, starting with a letter."
            : "Apps of the project reach it by this name."}
        </p>
      </div>
      <div className="flex flex-wrap gap-4">
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-engine`} className="font-medium">Engine</label>
          <Select id={`${id}-engine`} value={engine} onChange={(event) => pickEngine(event.target.value)}>
            {engines.map((e) => <option key={e.key} value={e.key}>{e.label}</option>)}
          </Select>
        </div>
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-version`} className="font-medium">Version</label>
          <Select id={`${id}-version`} value={version} onChange={(event) => setVersion(event.target.value)}>
            {offered?.versions.map((v) => <option key={v}>{v}</option>)}
          </Select>
        </div>
      </div>
      {offered && !offered.supports_backup && (
        <p className="text-muted-foreground">{offered.label} can't be backed up yet.</p>
      )}
      {problem !== null && <StartProblem error={problem} place={place} />}
      <div>
        <Button type="submit" variant="primary" disabled={busy || !place || !NAME.test(name)}>Create database</Button>
      </div>
    </form>
  )
}
