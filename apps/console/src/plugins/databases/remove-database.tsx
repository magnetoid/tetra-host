"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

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
        <Field label={<>Type {name} to confirm</>} className="mt-4 wrap-anywhere">
          <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()} />
        </Field>
      </ConfirmDialog>
    </section>
  )
}
