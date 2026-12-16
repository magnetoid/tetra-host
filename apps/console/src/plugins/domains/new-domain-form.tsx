"use client"

import Link from "next/link"
import { useId, useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Select } from "@/components/ui/select"
import type { Address } from "@/contract/domains"
import type { ProjectDetail } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

import { AddAddress } from "./add-address"
import { AddressList } from "./address-list"

/** Connects a domain: first what it opens, then the domain, then the records it needs. */
export function NewDomainForm({
  projects,
  start,
}: {
  projects: { slug: string; name: string }[]
  /** The project it was started from. */
  start: ProjectDetail | null
}) {
  const id = useId()
  const latest = useRef(start?.slug ?? "")
  const [slug, setSlug] = useState(start?.slug ?? "")
  const [project, setProject] = useState(start)
  const [chosen, setChosen] = useState<string | null>(null)
  const [added, setAdded] = useState<Address[] | null>(null)
  const apps = project?.services.filter((s) => s.kind === "app") ?? []
  const app = chosen ?? project?.mainApp ?? null

  async function choose(next: string) {
    latest.current = next
    setSlug(next)
    setProject(null)
    setChosen(null)
    if (!next) return
    try {
      const found = await api<ProjectDetail>(`/console/projects/${encodeURIComponent(next)}`)
      // Another one may have been chosen while this was read.
      if (latest.current === next) setProject(found)
    } catch (error) {
      if (latest.current !== next) return
      setSlug("")
      toast.error(reasonOf(error))
    }
  }

  if (projects.length === 0) {
    return (
      <section className="max-w-[560px]">
        <h2 className="text-base font-semibold">Domain</h2>
        <p className="mt-1.5 mb-4">A domain opens an app, and there is no project yet.</p>
        <Button asChild><Link href="/new/project">Add your first project</Link></Button>
      </section>
    )
  }
  if (project && added) {
    const home = projectLink(project.slug, "domains", { env: project.environment.slug, app, mainApp: project.mainApp })
    return (
      <section className="max-w-[720px]">
        <h2 className="text-base font-semibold">Connect it</h2>
        <p className="mt-1.5 mb-4">
          Add these records where the DNS of your domain is kept. They can take a while to count. You can leave this page and check later.
        </p>
        <AddressList label="New domain" addresses={added} canChange onChange={setAdded} />
        <Button asChild className="mt-5"><Link href={home}>Go to the domains of {project.name}</Link></Button>
      </section>
    )
  }
  return (
    <section className="max-w-[560px]">
      <h2 className="mb-[18px] text-base font-semibold">Domain</h2>
      <AddAddress project={slug} env={project?.environment.slug ?? "production"} app={app} onAdded={(address) => setAdded([address])}>
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-project`} className="font-medium">Project it opens</label>
          <Select id={`${id}-project`} value={slug} onChange={(event) => void choose(event.target.value)}>
            <option value="">Choose a project</option>
            {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </Select>
          {project && apps.length === 0 && <p className="text-[13px] text-muted-foreground">This project has no app yet. Add one first.</p>}
        </div>
        {apps.length > 1 && (
          <div className="grid gap-1.5">
            <label htmlFor={`${id}-app`} className="font-medium">App</label>
            <Select id={`${id}-app`} value={app ?? ""} onChange={(event) => setChosen(event.target.value)}>
              {apps.map((a) => <option key={a.name} value={a.name}>{a.name}</option>)}
            </Select>
          </div>
        )}
      </AddAddress>
    </section>
  )
}
