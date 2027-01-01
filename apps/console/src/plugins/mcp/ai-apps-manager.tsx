"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { AiAppMayChoice } from "@/components/connect/ai-app-may-choice"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import { LASTS, type AiApp, type AiAppMade, type AiAppMay, type AiApps } from "@/contract/ai-apps"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"

function about(key: AiApp): string {
  const facts = [
    key.host,
    key.expiresAt && `${key.expired ? "expired" : "until"} ${formatDay(key.expiresAt)}`,
    key.lastUsedAt ? `last used ${formatDay(key.lastUsedAt)}` : "never used",
  ].filter(Boolean).join(", ")
  // A website's name stays as it is written.
  return key.host ? facts : facts[0].toUpperCase() + facts.slice(1)
}

export function AiAppsManager({ address, signIn, keys }: AiApps) {
  const router = useRouter()
  const [name, setName] = useState("")
  const [may, setMay] = useState<AiAppMay>("look")
  const [days, setDays] = useState("90")
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<AiAppMade | null>(null)
  const [leaving, setLeaving] = useState<AiApp | null>(null)

  async function connect(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    try {
      const body = { name: name.trim(), changes: may === "change", days: Number(days) }
      setMade(await api<AiAppMade>("/console/ai-apps", { method: "POST", body }))
      setName("")
      setMay("look")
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

  const makeKey = (
    <form onSubmit={connect} className="mt-5 grid gap-5">
      <div className="flex flex-wrap items-end gap-2.5">
        <Field label="Name" className="min-w-[220px] flex-1">
          <Input value={name} maxLength={60} onChange={(event) => setName(event.target.value)} placeholder="Claude on my laptop" />
        </Field>
        <Field label="Works for">
          <Select value={days} onChange={(event) => setDays(event.target.value)}>
            {LASTS.map((d) => <option key={d} value={d}>{d === 365 ? "1 year" : `${d} days`}</option>)}
          </Select>
        </Field>
      </div>
      <AiAppMayChoice value={may} onChange={setMay} />
      <div>
        <Button type="submit" variant="primary" disabled={busy || !name.trim()}>Make a key</Button>
      </div>
    </form>
  )

  return (
    <>
      <section aria-labelledby="connect" className="min-w-0">
        <h2 id="connect" className="text-base font-semibold">Connect an AI app</h2>
        <p className="mt-1.5 max-w-[560px] text-muted-foreground">
          Claude and other AI apps that speak MCP can work with your projects for you. They can never do more than you can.
          What an AI app reads, such as names, addresses and logs, goes to the company that runs it.
        </p>
        <div className="mt-[18px] grid gap-1.5">
          <p id="address">Address</p>
          <div className="flex items-center gap-2 rounded-lg border border-border py-1 pr-1 pl-3">
            <code aria-labelledby="address" className="min-w-0 flex-1 font-mono text-[13px] wrap-anywhere">{address}</code>
            <CopyButton text={address} what="Address" />
          </div>
        </div>
        {signIn ? <Steps address={address} /> : makeKey}
      </section>

      {signIn && (
        <section aria-labelledby="keys" className="min-w-0">
          <h2 id="keys" className="text-base font-semibold">{"For apps that can't sign in"}</h2>
          <p className="mt-1.5 max-w-[560px] text-muted-foreground">Make a key and give it to the app, with the address above.</p>
          {makeKey}
        </section>
      )}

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
        text={`It stops working at once. To use it again, ${leaving?.host ? "connect it again" : "make a new key"}.`}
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

function Command({ text, what }: { text: string; what: string }) {
  return (
    <div className="mt-1.5 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
      <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{text}</code>
      <CopyButton text={text} what={what} />
    </div>
  )
}

/** From the help pages of both companies, as they were on 26 December 2026. */
function Steps({ address }: { address: string }) {
  return (
    <div className="mt-5 grid gap-5">
      <div>
        <h3 className="font-semibold">In Claude</h3>
        <ol className="mt-1 list-decimal space-y-1 pl-4 text-muted-foreground">
          <li>Open Connectors, choose Add, then Add custom connector.</li>
          <li>Enter the address and press Continue. Leave the sign-in method that Claude chose.</li>
          <li>Press Add, then Connect. You come here to say what it may do.</li>
        </ol>
        <p className="mt-1.5 text-muted-foreground">
          On a Team or Enterprise plan an owner adds it for the organization. Then everybody presses Connect for themselves.
        </p>
      </div>
      <div>
        <h3 className="font-semibold">In ChatGPT, on the web</h3>
        <ol className="mt-1 list-decimal space-y-1 pl-4 text-muted-foreground">
          <li>Open Plugins, press the plus button, then Add custom MCP server.</li>
          <li>Enter a name and the address, and choose OAuth.</li>
          <li>Press Create as a plugin, then connect it.</li>
        </ol>
        <p className="mt-1.5 text-muted-foreground">
          Whether you can add one depends on your plan and workspace. If you connect again and let it do more or less, press Refresh there.
        </p>
      </div>
      <div>
        <h3 className="font-semibold">In Claude Code</h3>
        <Command text={`claude mcp add --transport http tetra ${address}`} what="Command to add" />
        <Command text="claude mcp login tetra" what="Command to sign in" />
      </div>
      <p className="text-muted-foreground">{"If an app asks for a client ID or secret, it can't sign in this way. Use a key."}</p>
    </div>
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
        <Command text={command} what="Command" />
      </div>
    </div>
  )
}
