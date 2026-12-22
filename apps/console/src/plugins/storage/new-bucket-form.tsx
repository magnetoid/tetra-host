"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import type { BucketMade } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

import { credentialsOf } from "./credentials"

export function NewBucketForm({ projects, project }: { projects: { slug: string; name: string }[]; project: string }) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [into, setInto] = useState(project)
  const [name, setName] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<BucketMade | null>(null)

  async function create(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    if (!name.trim()) return setProblem("Give the bucket a name.")
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      setMade(await api<BucketMade>(`/console/projects/${encodeURIComponent(into)}/storage`, { method: "POST", body: { name } }))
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
      <h2 className="text-base font-semibold">File storage</h2>
      <p className="-mt-2 text-muted-foreground">
        A bucket keeps uploads and large files. Apps reach it with any S3 library.
      </p>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-project`} className="font-medium">Project</label>
        <Select id={`${id}-project`} value={into} onChange={(event) => setInto(event.target.value)}>
          {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
        </Select>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input id={`${id}-name`} value={name} autoComplete="off" placeholder="Uploads" maxLength={60} onChange={(event) => setName(event.target.value)} />
      </div>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div>
        <Button type="submit" variant="primary" disabled={busy}>Create bucket</Button>
      </div>
    </form>
      {made && (
        <ShownOnce
          title={`${made.bucket.label} is ready`}
          text="Copy these now and keep them with your app's settings. The secret isn't shown again."
          value={credentialsOf(made)}
          what="Credentials"
          onDone={() => router.push(projectLink(into, "settings/storage"))}
        />
      )}
    </>
  )
}
