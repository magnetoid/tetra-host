"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"

export function DeleteKeptData({ project, id, name }: { project: string; id: string; name: string }) {
  const router = useRouter()
  const sending = useRef(false)
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState("")

  async function remove() {
    if (typed !== name || sending.current) return
    sending.current = true
    try {
      await api(
        `/console/projects/${encodeURIComponent(project)}/kept-data/${encodeURIComponent(id)}?${new URLSearchParams({ confirm: name })}`,
        { method: "DELETE" },
      )
      toast(`The data of ${name} is deleted.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setAsking(false)
    router.refresh()
    sending.current = false
  }

  return (
    <>
      <Button aria-label={`Delete the data of ${name}`} onClick={() => { setTyped(""); setAsking(true) }}>
        Delete the data
      </Button>
      <ConfirmDialog
        open={asking}
        title={`Delete the data of ${name}?`}
        text={`The data of ${name} is deleted, and its backups on this server. Those off the server stay until their date. This can't be undone.`}
        confirm="Delete the data"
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
    </>
  )
}
