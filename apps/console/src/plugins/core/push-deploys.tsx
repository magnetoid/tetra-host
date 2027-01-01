"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import { Dialog } from "@/components/ui/dialog"
import { api, reasonOf } from "@/lib/api-client"

type Props = {
  /** `/console/projects/{slug}/settings/git/pushes?env=…&app=…` */
  path: string
  branch: string
  pushes: string
  pushUrl: string
  canChange: boolean
}
type Hook = { url: string; secret: string; pushes: string }

/** Whether a push to the branch deploys the app, through a GitHub webhook. */
export function PushDeploys({ path, branch, pushes, pushUrl, canChange }: Props) {
  const router = useRouter()
  const [previews, setPreviews] = useState(true)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [made, setMade] = useState<Hook | null>(null)
  const on = pushes !== "no"

  async function turnOn(withPreviews: boolean) {
    setBusy(true)
    try {
      setMade(await api<Hook>(path, { method: "POST", body: { previews: withPreviews } }))
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function turnOff() {
    setAsking(false)
    setBusy(true)
    try {
      await api(path, { method: "DELETE" })
      toast("Pushes aren't deployed any more.")
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="push-deploys" className="mt-8 border-t border-border pt-6">
      <h3 id="push-deploys" className="font-semibold">Deploy on push</h3>
      <p className="mt-1 text-muted-foreground">
        {pushes === "previews"
          ? `Each push to ${branch} is deployed. Other branches get a preview.`
          : pushes === "yes"
            ? `Each push to ${branch} is deployed.`
            : `Pushes to ${branch} aren't deployed on their own. Turn this on, or use Deploy after a push.`}
      </p>
      {on && pushUrl && (
        <div className="mt-3 flex max-w-[640px] items-center gap-2">
          <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-2.5 py-1.5 font-mono text-[12px]">{pushUrl}</code>
          <CopyButton text={pushUrl} what="webhook address" />
        </div>
      )}
      {!canChange ? (
        <p className="mt-3 text-[13px] text-muted-foreground">Only team owners and admins can change this.</p>
      ) : on ? (
        <div className="mt-4 flex flex-wrap gap-2.5">
          <Button onClick={() => turnOn(pushes === "previews")} disabled={busy}>Make a new secret</Button>
          <Button variant="danger" onClick={() => setAsking(true)} disabled={busy}>Stop deploying on push</Button>
        </div>
      ) : (
        <div className="mt-4 grid justify-items-start gap-3">
          <Checkbox label="Also make a preview of each other branch" checked={previews} onChange={(event) => setPreviews(event.target.checked)} />
          <Button variant="primary" onClick={() => turnOn(previews)} disabled={busy}>
            {busy ? "Turning on…" : "Deploy on each push"}
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={asking}
        title="Stop deploying on push?"
        text="GitHub's webhook stops working. Delete it on GitHub too, or it keeps reporting failures."
        confirm="Stop deploying on push"
        danger
        onConfirm={turnOff}
        onClose={() => setAsking(false)}
      />
      {made && (
        <WebhookShownOnce
          hook={made}
          onClose={() => {
            setMade(null)
            router.refresh()
          }}
        />
      )}
    </section>
  )
}

/** The address and secret to paste into GitHub. The secret isn't shown again. */
function WebhookShownOnce({ hook, onClose }: { hook: Hook; onClose: () => void }) {
  return (
    <Dialog
      open role="alertdialog" size="middle" title="Add this webhook on GitHub" onClose={onClose}
      text="In the repository on GitHub, open Settings, then Webhooks, then Add webhook. The secret isn't shown again: if it's lost, make a new one."
      footer={<Button variant="primary" onClick={onClose}>Done</Button>}
    >
      <dl className="mt-4 grid gap-3">
        {[
          ["Payload URL", hook.url, "webhook address"],
          ["Secret", hook.secret, "secret"],
        ].map(([label, value, what]) => (
          <div key={label}>
            <dt className="text-[13px] text-muted-foreground">{label}</dt>
            <dd className="mt-1 flex items-center gap-2 rounded-lg border border-border px-3 py-2">
              <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{value}</code>
              <CopyButton text={value} what={what} />
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-[13px] text-muted-foreground">
        Set Content type to application/json and leave Just the push event chosen.
      </p>
    </Dialog>
  )
}
