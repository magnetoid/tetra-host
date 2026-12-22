"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import type { AiKeyMade } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

import { keyText } from "./words"

export function NewAiKeyForm({ projects, project }: { projects: { slug: string; name: string }[]; project: string }) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [into, setInto] = useState(project)
  const [label, setLabel] = useState("")
  const [limit, setLimit] = useState("10")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<AiKeyMade | null>(null)

  async function create(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    const amount = Number(limit)
    if (!label.trim()) return setProblem("Give the key a name.")
    if (!(amount > 0)) return setProblem("Set a monthly limit above $0.")
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      setMade(await api<AiKeyMade>(`/console/projects/${encodeURIComponent(into)}/ai-access`, {
        method: "POST", body: { label, limit: amount },
      }))
      return
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <>
      <form noValidate onSubmit={create} className="grid max-w-[560px] gap-[18px]">
        <h2 className="text-base font-semibold">AI model access</h2>
        <p className="-mt-2 text-muted-foreground">
          A key lets an app ask AI models. It stops answering for the rest of the month when it reaches its limit.
        </p>
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-project`} className="font-medium">Project</label>
          <Select id={`${id}-project`} value={into} onChange={(event) => setInto(event.target.value)}>
            {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </Select>
        </div>
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-label`} className="font-medium">Name</label>
          <Input id={`${id}-label`} value={label} autoComplete="off" placeholder="Support chat" maxLength={80} onChange={(event) => setLabel(event.target.value)} />
        </div>
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-limit`} className="font-medium">Monthly limit in dollars</label>
          <Input
            id={`${id}-limit`} className="max-w-[160px]" inputMode="decimal" value={limit} autoComplete="off"
            onChange={(event) => setLimit(event.target.value)}
          />
        </div>
        {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
        <div>
          <Button type="submit" variant="primary" disabled={busy}>Create key</Button>
        </div>
      </form>
      {made && (
        <ShownOnce
          title={`${made.key.label} is ready`}
          text="Copy the key now and keep it in your app's variables. It isn't shown again."
          value={keyText(made)}
          what="Key"
          onDone={() => router.push(projectLink(into, "settings/ai-access"))}
        />
      )}
    </>
  )
}
