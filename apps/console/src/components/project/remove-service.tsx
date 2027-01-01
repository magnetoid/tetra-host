"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Checkbox } from "@/components/ui/choice"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Service } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

/** Takes a service off the server once its name was typed. */
export function RemoveService({ project, env, service, leadsTo, onClose }: {
  project: string
  env: string
  service: Service
  /** The address to open afterwards, from a page that goes along with the service. */
  leadsTo?: string
  onClose: () => void
}) {
  const { id, name, kind, origin } = service
  // An app keeps its volumes unless asked. One from Git may have none.
  const dataBox = kind === "app"
  const stays = origin === "git" ? "Files in its volumes stay on the server and are listed on Overview." : "Its data stays on the server and is listed on Overview."
  const router = useRouter()
  const sending = useRef(false)
  const [typed, setTyped] = useState("")
  const [data, setData] = useState(false)

  async function remove() {
    if (typed !== name || sending.current) return
    sending.current = true
    const query = new URLSearchParams({ confirm: name, env })
    if (data) query.set("data", "true")
    try {
      await api(`/console/projects/${encodeURIComponent(project)}/services/${encodeURIComponent(id)}?${query}`, { method: "DELETE" })
      toast(`${name} is removed.`)
      if (leadsTo) router.push(leadsTo)
      else router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    onClose()
  }

  return (
    <ConfirmDialog
      open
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
      onClose={onClose}
    >
      {dataBox && (
        <Checkbox className="mt-4" label="Also delete its data" checked={data} onChange={(event) => setData(event.target.checked)} />
      )}
      {dataBox && !data && <p className="mt-1.5 text-[13px] text-muted-foreground">{stays}</p>}
      {data && <p className="mt-1.5 text-[13px] text-muted-foreground">Its backups on this server go too. Those off the server stay until their date.</p>}
      <Field label={<>Type {name} to confirm</>} className="mt-4 wrap-anywhere">
        <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)}
          onKeyDown={(event) => event.key === "Enter" && void remove()} />
      </Field>
    </ConfirmDialog>
  )
}
