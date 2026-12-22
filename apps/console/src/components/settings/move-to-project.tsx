"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Select } from "@/components/ui/select"
import { api, reasonOf } from "@/lib/api-client"

export type Unplaced = { id: string; name: string; detail: string }

/**
 * Things of the team that belong to no project, each with a project to move it into.
 * `segment` is their part of the address that moves one: `uptime` in `/console/projects/{slug}/uptime/{id}/move`.
 * It is text because server components use this, and those can't pass a function.
 * Without `canMove` they are only listed, for people the move would be refused to.
 */
export function MoveToProject({
  label,
  items: initial,
  projects,
  segment,
  canMove = true,
}: {
  label: string
  items: Unplaced[]
  projects: { slug: string; name: string }[]
  segment: string
  canMove?: boolean
}) {
  const [items, setItems] = useState(initial)
  const [picked, setPicked] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)

  async function move(item: Unplaced) {
    const project = picked[item.id] ?? projects[0]?.slug
    if (!project || busy) return
    setBusy(item.id)
    try {
      await api(`/console/projects/${encodeURIComponent(project)}/${segment}/${encodeURIComponent(item.id)}/move`, { method: "POST" })
      setItems((all) => all.filter((i) => i.id !== item.id))
      toast(`${item.name} is now in ${projects.find((p) => p.slug === project)?.name ?? project}.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  if (items.length === 0) return <p className="text-muted-foreground">Every one belongs to a project now.</p>
  return (
    <ul aria-label={label} className="max-w-[720px] border-t border-border">
      {items.map((item) => (
        <li key={item.id} className="flex flex-col gap-2 border-b border-border py-3 sm:flex-row sm:items-center sm:gap-3">
          <div className="min-w-0 flex-1">
            <div className="font-medium wrap-anywhere">{item.name}</div>
            <div className="text-[13px] text-muted-foreground wrap-anywhere">{item.detail}</div>
          </div>
          {canMove && projects.length > 0 && (
            <div className="flex gap-2">
              <Select
                aria-label={`Project for ${item.name}`}
                value={picked[item.id] ?? projects[0].slug}
                onChange={(event) => setPicked((p) => ({ ...p, [item.id]: event.target.value }))}
              >
                {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
              </Select>
              <Button disabled={busy === item.id} onClick={() => move(item)}>Move</Button>
            </div>
          )}
        </li>
      ))}
    </ul>
  )
}
