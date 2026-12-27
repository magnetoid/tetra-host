"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"

import { PlaceText } from "@/components/project/place-picker"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { AppAdded, Environment } from "@/contract/projects"
import type { RepositoryCheck } from "@/contract/repositories"
import { api, reasonOf } from "@/lib/api-client"
import { appLink } from "@/lib/project-link"

import { RepositoryKeyPart } from "./repository-key"

/** "shop" from "github.com/acme/shop.git" */
const nameFrom = (repository: string) => /[/:]([^/:]+?)(?:\.git)?\/*$/.exec(repository.trim())?.[1] ?? ""

/** Brings an app from a repository online, as a new project or inside one. */
export function NewProjectForm({
  projects,
  into,
  environment,
  canChangeKeys = true,
}: {
  projects: { slug: string; name: string }[]
  /** The project this was started from, and the environment. The app goes there then. */
  into?: string
  environment?: Environment
  /** Members see a key and check it. Owners and admins make one. */
  canChangeKeys?: boolean
}) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [target, setTarget] = useState(into ?? "")
  const [repository, setRepository] = useState("")
  const [branch, setBranch] = useState("main")
  const [typedName, setName] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // What the last check found, when the panel couldn't read the repository.
  const [unread, setUnread] = useState<RepositoryCheck | null>(null)
  // Named after the repository until a name is typed.
  const name = typedName ?? nameFrom(repository)

  async function create(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    const place = environment && environment.slug !== "production" ? environment.slug : undefined
    try {
      // A deployment of a repository that can't be read would only fail, minutes later.
      const found = await api<RepositoryCheck>("/repositories/check", { method: "POST", body: { repository } })
      if (!found.readable) {
        setUnread(found)
        setProblem(
          found.reason === "no_access"
            ? "The panel can't read this repository. Check the address, or use a private repository."
            : found.message,
        )
        sending.current = false
        return setBusy(false)
      }
      setUnread(null)
      const { slug, app, deploymentId } = await api<AppAdded>(
        target
          ? `/console/projects/${encodeURIComponent(target)}/apps${place ? `?${new URLSearchParams({ env: place })}` : ""}`
          : "/console/projects",
        { method: "POST", body: { name, repository, branch } },
      )
      // Stays busy until the new page is there.
      return router.push(appLink(slug, app, "deployments", { env: place, id: deploymentId }))
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={create} className="grid max-w-[560px] gap-[18px]">
      <h2 className="text-base font-semibold">{into ? "App from Git" : "Project from Git"}</h2>
      {into && <PlaceText project={projects.find((p) => p.slug === into)?.name} environment={environment?.name} />}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-repository`} className="font-medium">Git repository</label>
        <Input
          id={`${id}-repository`} value={repository} autoFocus autoComplete="off" spellCheck={false}
          placeholder="github.com/acme/shop" aria-describedby={`${id}-repository-help`}
          onChange={(event) => {
            setRepository(event.target.value)
            setUnread(null)
          }}
        />
        <p id={`${id}-repository-help`} className="text-[13px] text-muted-foreground">
          It is built with its Dockerfile. Without one, the way to build it is worked out from the code.
        </p>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-branch`} className="font-medium">Branch to deploy</label>
        <Input id={`${id}-branch`} value={branch} autoComplete="off" spellCheck={false} onChange={(event) => setBranch(event.target.value)} />
      </div>
      {!into && projects.length > 0 && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-target`} className="font-medium">Add it to</label>
          <Select id={`${id}-target`} value={target} onChange={(event) => setTarget(event.target.value)}>
            <option value="">A new project</option>
            {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </Select>
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">{target ? "App name" : "Project name"}</label>
        <Input id={`${id}-name`} value={name} autoComplete="off" onChange={(event) => setName(event.target.value)} />
      </div>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      {unread && (unread.reason === "no_access" || unread.reason === "host_changed") && (
        <RepositoryKeyPart
          repository={repository}
          start={unread.key}
          canChange={canChangeKeys}
          onReadable={() => setProblem(null)}
          inForm
        />
      )}
      <div>
        <Button type="submit" variant="primary" disabled={busy}>Deploy</Button>
      </div>
    </form>
  )
}
