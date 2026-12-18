"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { DatabaseAction } from "@/contract/databases"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** Start, stop and restart. */
export function DatabaseActions({ id, name }: { id: string; name: string }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)

  async function run(action: "start" | "stop" | "restart") {
    setBusy(true)
    try {
      await api<DatabaseAction>(`/databases/${encodeURIComponent(id)}/${action}`, { method: "POST" })
      toast(`${name} is ${{ start: "started", stop: "stopped", restart: "restarted" }[action]}.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={() => run("start")}>Start</Button>
      <Button disabled={busy} onClick={() => run("stop")}>Stop</Button>
      <Button disabled={busy} onClick={() => run("restart")}>Restart</Button>
    </div>
  )
}

/** Asks for the name: the data and every backup go with it. */
export function RemoveDatabase({ project, env, serviceId, name }: { project: string; env: string; serviceId: string; name: string }) {
  const router = useRouter()
  const sending = useRef(false)
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState("")

  async function remove() {
    if (typed !== name || sending.current) return
    sending.current = true
    const query = new URLSearchParams({ confirm: name, env })
    try {
      await api(`/console/projects/${encodeURIComponent(project)}/services/${encodeURIComponent(serviceId)}?${query}`, {
        method: "DELETE",
      })
      toast(`${name} is removed.`)
      return router.push(projectLink(project, "overview", { env }))
    } catch (error) {
      setAsking(false)
      toast.error(reasonOf(error))
    }
    sending.current = false
  }

  return (
    <section aria-labelledby="remove-database" className="border-t border-border pt-5">
      <h3 id="remove-database" className="text-base font-semibold">Remove database</h3>
      <p className="mt-1 mb-3 text-muted-foreground">Its data and all of its backups are deleted. This can't be undone.</p>
      <Button variant="danger" onClick={() => { setTyped(""); setAsking(true) }}>Remove database</Button>
      <ConfirmDialog
        open={asking}
        title={`Remove ${name}?`}
        text={`${name}, its data and all of its backups are deleted. This can't be undone.`}
        confirm="Remove database"
        danger
        disabled={typed !== name}
        onConfirm={remove}
        onClose={() => setAsking(false)}
      >
        <label className="mt-4 grid gap-1.5 wrap-anywhere">
          Type {name} to confirm
          <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()} />
        </label>
      </ConfirmDialog>
    </section>
  )
}
