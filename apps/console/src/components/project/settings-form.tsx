"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"

export type Field = { name: string; label: string; help?: string; type?: "text" | "time" | "number" | "email" }

/** Edits one section of a project's settings. Only what changed is sent. */
export function SettingsForm({
  project,
  section,
  fields,
  values,
  app,
}: {
  project: string
  section: string
  fields: Field[]
  values: Record<string, string>
  app?: string | null
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [saved, setSaved] = useState(values)
  const [typed, setTyped] = useState(values)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const changed = Object.fromEntries(fields.flatMap(({ name }) => (typed[name] === saved[name] ? [] : [[name, typed[name]]])))
  const same = Object.keys(changed).length === 0

  async function save(event: FormEvent) {
    event.preventDefault()
    if (same || sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const query = app ? `?${new URLSearchParams({ app })}` : ""
      const now = await api<Record<string, string>>(
        `/console/projects/${encodeURIComponent(project)}/settings/${section}${query}`,
        { method: "PATCH", body: changed },
      )
      setSaved(now)
      // Keep anything typed while this was being saved.
      setTyped((current) => ({ ...now, ...Object.fromEntries(Object.entries(current).filter(([k, v]) => v !== typed[k])) }))
      toast("Changes saved")
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return (
    <form noValidate onSubmit={save} className="grid max-w-[560px] gap-[18px]">
      {fields.map(({ name, label, help, type = "text" }) => (
        <div key={name} className="grid gap-1.5">
          <label htmlFor={`${id}-${name}`} className="font-medium">{label}</label>
          <Input
            id={`${id}-${name}`}
            type={type}
            value={typed[name] ?? ""}
            aria-describedby={help && `${id}-${name}-help`}
            onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
          />
          {help && <p id={`${id}-${name}-help`} className="text-[13px] text-muted-foreground">{help}</p>}
        </div>
      ))}
      {problem && <p role="alert" className="text-status-err">{problem}</p>}
      <div>
        <Button type="submit" variant="primary" disabled={same || busy}>Save changes</Button>
      </div>
    </form>
  )
}
