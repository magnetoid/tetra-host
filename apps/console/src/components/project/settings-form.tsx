"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { api, reasonOf } from "@/lib/api-client"
import { asText } from "@/lib/format"

export type Field = {
  name: string
  label: string
  help?: string
  type?: "text" | "time" | "number" | "email"
  /** Pick one of these instead of typing. */
  options?: (string | { value: string; label: string })[]
}

/** Edits one section of settings, at `path`. Only what changed is sent. */
export function SettingsForm({
  path,
  fields,
  values,
  sendAll = false,
}: {
  path: string
  fields: Field[]
  values: Record<string, string>
  /** For an address that wants every field, changed or not. */
  sendAll?: boolean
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
      const body = sendAll ? Object.fromEntries(fields.map(({ name }) => [name, typed[name]])) : changed
      const now = asText(await api<Record<string, unknown>>(path, { method: "PATCH", body }))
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
      {fields.map(({ name, label, help, type = "text", options }) => (
        <div key={name} className="grid gap-1.5">
          <label htmlFor={`${id}-${name}`} className="font-medium">{label}</label>
          {options ? (
            <Select
              id={`${id}-${name}`}
              value={typed[name]}
              aria-describedby={help && `${id}-${name}-help`}
              onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
            >
              {options.map((option) => {
                const { value, label } = typeof option === "string" ? { value: option, label: option } : option
                return <option key={value} value={value}>{label}</option>
              })}
            </Select>
          ) : (
            <Input
              id={`${id}-${name}`}
              type={type}
              value={typed[name] ?? ""}
              aria-describedby={help && `${id}-${name}-help`}
              onChange={(event) => setTyped({ ...typed, [name]: event.target.value })}
            />
          )}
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
