"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import type { Service } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

import { useDeploymentAction } from "./use-deployment-action"

const PAST = { start: "started", stop: "stopped", restart: "restarted" } as const

/** Where an app or a database is started, stopped and restarted. An app from Git is started by deploying it. */
function actionsOf({ kind, origin, ref }: Service): string | null {
  if (kind === "database") return `/databases/${encodeURIComponent(ref)}`
  return origin === "template" || origin === "imported" ? `/apps/${encodeURIComponent(ref)}` : null
}

/** What can be done with a service, in its row and on an app's page. */
export function ServiceMenu({ project, env, service, removable = true }: {
  project: string
  env: string
  service: Service
  removable?: boolean
}) {
  const { id, name, kind } = service
  const actions = actionsOf(service)
  // Template and imported apps keep their volumes unless asked.
  const dataBox = kind === "app" && actions !== null
  const router = useRouter()
  const sending = useRef(false)
  const { busy, start } = useDeploymentAction(project)
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState("")
  const [data, setData] = useState(false)

  async function run(action: keyof typeof PAST) {
    try {
      await api(`${actions}/${action}`, { method: "POST" })
      toast(`${name} is ${PAST[action]}.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
  }

  async function remove() {
    if (typed !== name || sending.current) return
    sending.current = true
    const query = new URLSearchParams({ confirm: name, env })
    if (data) query.set("data", "true")
    try {
      await api(`/console/projects/${encodeURIComponent(project)}/services/${encodeURIComponent(id)}?${query}`, { method: "DELETE" })
      toast(`${name} is removed.`)
      setAsking(false)
      router.refresh()
    } catch (error) {
      setAsking(false)
      toast.error(reasonOf(error))
    }
    sending.current = false
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button aria-label={`Actions for ${name}`} className="h-8 border-transparent px-2 text-muted-foreground">
            <span aria-hidden>•••</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {removable && service.origin === "git" && (
            <DropdownMenuItem disabled={busy} onSelect={() => void start("deploy", { env, app: name }, env)}>Deploy</DropdownMenuItem>
          )}
          {actions && (["start", "stop", "restart"] as const).map((action) => (
            <DropdownMenuItem key={action} onSelect={() => void run(action)}>
              {action[0].toUpperCase() + action.slice(1)}
            </DropdownMenuItem>
          ))}
          {removable && (
            <DropdownMenuItem onSelect={() => { setTyped(""); setData(false); setAsking(true) }}>Remove</DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog
        open={asking}
        title={`Remove ${name}?`}
        text={
          kind === "database"
            ? `${name}, its data and all of its backups are deleted. This can't be undone.`
            : `${name} is stopped and removed from the project. This can't be undone.`
        }
        confirm="Remove"
        danger
        disabled={typed !== name}
        onConfirm={remove}
        onClose={() => setAsking(false)}
      >
        {dataBox && (
          <label className="mt-4 flex items-center gap-2">
            <input type="checkbox" checked={data} onChange={(event) => setData(event.target.checked)} />
            Also delete its data
          </label>
        )}
        {dataBox && !data && <p className="mt-1.5 text-[13px] text-muted-foreground">Its data stays on the server and is listed on Overview.</p>}
        {data && <p className="mt-1.5 text-[13px] text-muted-foreground">Its backups on this server go too. Those off the server stay until their date.</p>}
        <label className="mt-4 grid gap-1.5 wrap-anywhere">
          Type {name} to confirm
          <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()} />
        </label>
      </ConfirmDialog>
    </>
  )
}
