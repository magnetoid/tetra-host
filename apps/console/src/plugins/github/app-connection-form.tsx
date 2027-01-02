"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Dialog } from "@/components/ui/dialog"
import type { AppOnGitHub } from "@/contract/github"
import { api, reasonOf } from "@/lib/api-client"

type Choices = { pushes: boolean; previews: boolean }

/** `path` is that of the app at `/console/projects/{slug}/github`. */
export function PushChoices({ path, canChange, ...saved }: Choices & { path: string; canChange: boolean }) {
  const router = useRouter()
  const [chosen, setChosen] = useState<Choices>(saved)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)

  async function send(method: "PUT" | "DELETE", done: string) {
    setBusy(true)
    try {
      await api(path, { method, ...(method === "PUT" && { body: chosen }) })
      toast(done)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <div className="mt-4 grid justify-items-start gap-3">
      <Checkbox
        label="Deploy every push to the app's branch" disabled={!canChange}
        checked={chosen.pushes} onChange={(event) => setChosen({ ...chosen, pushes: event.target.checked })}
      />
      <Checkbox
        label="Make a preview of each other branch" about="Previews use the app's own variables." disabled={!canChange}
        checked={chosen.previews} onChange={(event) => setChosen({ ...chosen, previews: event.target.checked })}
      />
      {canChange ? (
        <div className="mt-1 flex flex-wrap gap-2.5">
          <Button
            variant="primary" disabled={busy || (chosen.pushes === saved.pushes && chosen.previews === saved.previews)}
            onClick={() => void send("PUT", "Saved")}
          >
            Save
          </Button>
          <Button variant="danger" disabled={busy} onClick={() => setAsking(true)}>Stop using the connection</Button>
        </div>
      ) : <p className="text-[13px] text-muted-foreground">Only team owners and admins can change this.</p>}
      <ConfirmDialog
        open={asking} danger title="Stop using the connection for this app?" confirm="Stop using it"
        text="The app goes on running. Pushes aren't deployed any more, and a private repository then needs a deploy key."
        onConfirm={() => {
          setAsking(false)
          void send("DELETE", "The app is read by its address again.")
        }}
        onClose={() => setAsking(false)}
      />
    </div>
  )
}

/** For an app that was made from its address, with a webhook of its own. */
export function MoveOver({ path }: { path: string }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [old, setOld] = useState<string[]>([])

  async function move() {
    setBusy(true)
    try {
      const { oldWebhooks } = await api<AppOnGitHub>(path, { method: "PUT", body: { pushes: true, previews: false } })
      toast("Every push is deployed from now on.")
      if (oldWebhooks.length > 0) return setOld(oldWebhooks)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
      setBusy(false)
    }
  }

  function close() {
    setOld([])
    router.refresh()
  }

  return (
    <>
      <Button variant="primary" disabled={busy} onClick={move}>Use the connection</Button>
      <Dialog
        open={old.length > 0} role="alertdialog" size="middle" title="Delete the old webhook at GitHub" onClose={close}
        text="It doesn't work any more, so GitHub would report failures. In the repository, open Settings, then Webhooks, and delete the one with this address."
        footer={<Button variant="primary" onClick={close}>Done</Button>}
      >
        <ul className="mt-4 grid gap-2">
          {old.map((address) => <li key={address}><code className="font-mono text-[12px] wrap-anywhere">{address}</code></li>)}
        </ul>
      </Dialog>
    </>
  )
}
