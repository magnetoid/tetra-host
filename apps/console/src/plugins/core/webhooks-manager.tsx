"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { ShownOnce } from "@/components/ui/shown-once"
import { EVENTS, type Webhook, type WebhookCreated, type WebhookTest } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

function whenSent(events: string): string {
  if (events.trim() === "*" || !events.trim()) return "Everything"
  return events.split(",").map((key) => EVENTS.find((e) => e.key === key.trim())?.label ?? key.trim()).join(", ")
}

export function WebhooksManager({ hooks }: { hooks: Webhook[] }) {
  const router = useRouter()
  const [name, setName] = useState("")
  const [url, setUrl] = useState("")
  const [picked, setPicked] = useState<string[]>(EVENTS.map((e) => e.key))
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<WebhookCreated | null>(null)
  const [deleting, setDeleting] = useState<Webhook | null>(null)

  async function send<T>(work: () => Promise<T>): Promise<T | undefined> {
    setBusy(true)
    try {
      return await work()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!url.trim() || picked.length === 0 || busy) return
    const events = picked.length === EVENTS.length ? "*" : picked.join(",")
    const created = await send(() =>
      api<WebhookCreated>("/account/notifications", { method: "POST", body: { name: name.trim() || url.trim(), url: url.trim(), events } }),
    )
    if (created) {
      setMade(created)
      setName("")
      setUrl("")
    }
  }

  async function test(hook: Webhook) {
    const answer = await send(() => api<WebhookTest>(`/account/notifications/${hook.id}/test`, { method: "POST" }))
    if (answer) {
      if (answer.ok) toast(`${hook.name} answered ${answer.status}.`)
      else toast.error(`${hook.name} didn't take it: ${answer.status}.`)
      router.refresh()
    }
  }

  return (
    <div className="grid max-w-[720px] gap-8">
      {hooks.length === 0 ? (
        <p className="text-muted-foreground">None yet.</p>
      ) : (
        <ul aria-label="Webhooks" className="divide-y divide-border border-y border-border">
          {hooks.map((hook) => (
            <li key={hook.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{hook.name}</p>
                <p className="truncate text-[13px] text-muted-foreground">{hook.url}</p>
                <p className="text-[13px] text-muted-foreground">
                  {`${whenSent(hook.events)}. ${hook.last_delivered_at ? `Last sent ${formatDayTime(hook.last_delivered_at)}, answered ${hook.last_status}.` : "Not sent yet."}`}
                </p>
              </div>
              <Button variant="link" aria-label={`Send a test to ${hook.name}`} disabled={busy} onClick={() => void test(hook)}>
                Send a test
              </Button>
              <Button variant="link" aria-label={`Delete ${hook.name}`} disabled={busy} onClick={() => setDeleting(hook)}>
                Delete
              </Button>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={add} aria-labelledby="new-hook" className="grid gap-3">
        <h3 id="new-hook" className="font-semibold">Add a webhook</h3>
        <div className="flex flex-wrap items-end gap-2.5">
          <label className="grid min-w-[180px] flex-1 gap-1.5">
            Name
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="Team chat" />
          </label>
          <label className="grid min-w-[260px] flex-[2] gap-1.5">
            Address
            <Input type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://" />
          </label>
        </div>
        <fieldset className="grid gap-1.5">
          <legend className="mb-1.5">When</legend>
          {EVENTS.map((e) => (
            <label key={e.key} className="flex items-center gap-2">
              <input
                type="checkbox"
                className="size-4 accent-primary"
                checked={picked.includes(e.key)}
                onChange={(event) => setPicked(event.target.checked ? [...picked, e.key] : picked.filter((k) => k !== e.key))}
              />
              {e.label}
            </label>
          ))}
        </fieldset>
        <div>
          <Button type="submit" variant="primary" disabled={busy || !url.trim() || picked.length === 0}>Add webhook</Button>
        </div>
      </form>

      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting?.name}?`}
        text="The panel stops calling it."
        confirm="Delete"
        danger
        onConfirm={() => {
          const hook = deleting
          setDeleting(null)
          if (hook) {
            void send(async () => {
              await api(`/account/notifications/${hook.id}`, { method: "DELETE" })
              toast(`${hook.name} is deleted.`)
              router.refresh()
            })
          }
        }}
        onClose={() => setDeleting(null)}
      />
      {made && (
        <ShownOnce
          title={`The signing secret of ${made.name}`}
          text={"Each call is signed with it, so your side can tell it came from the panel. It isn't shown again."}
          value={made.secret}
          what="Signing secret"
          onDone={() => (setMade(null), router.refresh())}
        />
      )}
    </div>
  )
}
