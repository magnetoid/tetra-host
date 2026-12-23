"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import { LASTS, type AiApp, type AiAppMade } from "@/contract/ai-apps"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"

const MAY = [
  { changes: false, label: "Only look", about: "It sees what you see: projects, logs, domains and databases, but no passwords." },
  { changes: true, label: "Look and make changes", about: "It can also deploy, restart, change variables, make databases, and add or delete mail domains, mail aliases and previews. It is told to ask you before each change." },
]

function about(key: AiApp): string {
  const used = key.lastUsedAt ? `last used ${formatDay(key.lastUsedAt)}` : "never used"
  if (!key.expiresAt) return used
  return key.expired ? `Expired ${formatDay(key.expiresAt)}, ${used}` : `Until ${formatDay(key.expiresAt)}, ${used}`
}

export function AiAppsManager({ address, keys }: { address: string; keys: AiApp[] }) {
  const router = useRouter()
  const [name, setName] = useState("")
  const [changes, setChanges] = useState(false)
  const [days, setDays] = useState("90")
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<AiAppMade | null>(null)
  const [leaving, setLeaving] = useState<AiApp | null>(null)

  async function connect(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    try {
      const body = { name: name.trim(), changes, days: Number(days) }
      setMade(await api<AiAppMade>("/console/ai-apps", { method: "POST", body }))
      setName("")
      setChanges(false)
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function disconnect(key: AiApp) {
    setBusy(true)
    try {
      await api(`/console/ai-apps/${key.id}`, { method: "DELETE" })
      toast(`${key.name} is disconnected.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <section aria-labelledby="connect" className="min-w-0">
        <h2 id="connect" className="text-base font-semibold">Connect an AI app</h2>
        <p className="mt-1.5 max-w-[560px] text-muted-foreground">
          Claude and other AI apps that speak MCP can work with your projects for you. They can never do more than you can.
          What an AI app reads, such as names, addresses and logs, goes to the company that runs it.
        </p>
        <form onSubmit={connect} className="mt-[18px] grid gap-5">
          <div className="grid gap-1.5">
            <p id="address">Address</p>
            <div className="flex items-center gap-2 rounded-lg border border-border py-1 pr-1 pl-3">
              <code aria-labelledby="address" className="min-w-0 flex-1 font-mono text-[13px] wrap-anywhere">{address}</code>
              <CopyButton text={address} what="Address" />
            </div>
          </div>
          <div className="flex flex-wrap items-end gap-2.5">
            <label className="grid min-w-[220px] flex-1 gap-1.5">
              Name
              <Input value={name} maxLength={60} onChange={(event) => setName(event.target.value)} placeholder="Claude on my laptop" />
            </label>
            <label className="grid gap-1.5">
              Works for
              <Select value={days} onChange={(event) => setDays(event.target.value)}>
                {LASTS.map((d) => <option key={d} value={d}>{d === 365 ? "1 year" : `${d} days`}</option>)}
              </Select>
            </label>
          </div>
          <fieldset className="grid gap-2.5">
            <legend className="mb-1.5">It may</legend>
            {MAY.map((may) => (
              <label key={may.label} className="flex items-start gap-2.5">
                <input
                  type="radio" name="changes" checked={changes === may.changes}
                  onChange={() => setChanges(may.changes)} className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="min-w-0">
                  {may.label}
                  <span className="block text-[13px] text-muted-foreground">{may.about}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <div>
            <Button type="submit" variant="primary" disabled={busy || !name.trim()}>Make a key</Button>
          </div>
        </form>
      </section>

      <section aria-labelledby="connected" className="min-w-0">
        <h2 id="connected" className="text-base font-semibold">Connected</h2>
        {keys.length === 0 ? (
          <p className="mt-[18px] text-muted-foreground">No AI apps yet.</p>
        ) : (
          <ul aria-label="Your AI apps" className="mt-[18px] divide-y divide-border border-y border-border">
            {keys.map((key) => (
              <li key={key.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-medium wrap-anywhere">{key.name}</span>
                    {key.expired ? <Badge tone="warn">Expired</Badge> : <Badge>{key.changes ? "May change" : "Only looks"}</Badge>}
                  </p>
                  <p className="text-[13px] text-muted-foreground">{about(key)}</p>
                </div>
                <Button variant="link" aria-label={`Disconnect ${key.name}`} disabled={busy} onClick={() => setLeaving(key)}>
                  Disconnect
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <ConfirmDialog
        open={leaving !== null}
        title={`Disconnect ${leaving?.name}?`}
        text="It stops working at once. To use it again, make a new key."
        confirm="Disconnect"
        danger
        onConfirm={() => {
          const key = leaving
          setLeaving(null)
          if (key) void disconnect(key)
        }}
        onClose={() => setLeaving(null)}
      />
      {made && (
        <ShownOnce
          title={`The key for ${made.name}`}
          text="Copy it now: it isn't shown again. Keep it secret, like a password."
          value={made.secret}
          what="Key"
          onDone={() => (setMade(null), router.refresh())}
        >
          <HowTo made={made} />
        </ShownOnce>
      )}
    </>
  )
}

function HowTo({ made }: { made: AiAppMade }) {
  const command = `claude mcp add --transport http tetra ${made.address} --header "Authorization: Bearer ${made.secret}"`
  return (
    <div className="mt-5 grid gap-4 text-[13px]">
      <div>
        <h3 className="font-semibold">In Claude</h3>
        <ol className="mt-1 list-decimal space-y-1 pl-4 text-muted-foreground">
          <li>Open Connectors, choose Add, then Add custom connector.</li>
          <li>Enter the address <code className="font-mono wrap-anywhere">{made.address}</code></li>
          <li>As sign-in method choose API key, sent as Authorization: Bearer, and enter the key.</li>
        </ol>
        <p className="mt-1.5 text-muted-foreground">
          Don't do this on a Team or Enterprise plan: there, everybody in the organization would act as you.
        </p>
      </div>
      <div>
        <h3 className="font-semibold">In Claude Code</h3>
        <div className="mt-1.5 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
          <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{command}</code>
          <CopyButton text={command} what="Command" />
        </div>
      </div>
    </div>
  )
}
