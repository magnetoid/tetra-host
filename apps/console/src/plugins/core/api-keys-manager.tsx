"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { ShownOnce } from "@/components/ui/shown-once"
import type { ApiKey, ApiKeyCreated } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"

const LASTS = [
  { days: 0, label: "Never expires" },
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "1 year" },
]

export function ApiKeysManager({ keys }: { keys: ApiKey[] }) {
  const router = useRouter()
  const [name, setName] = useState("")
  const [readOnly, setReadOnly] = useState(false)
  const [days, setDays] = useState("0")
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<ApiKeyCreated | null>(null)
  const [revoking, setRevoking] = useState<ApiKey | null>(null)

  async function make(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    try {
      const body = { name: name.trim(), read_only: readOnly, expires_in_days: Number(days) || null }
      setMade(await api<ApiKeyCreated>("/account/tokens", { method: "POST", body }))
      setName("")
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function revoke(key: ApiKey) {
    setBusy(true)
    try {
      await api(`/account/tokens/${key.id}`, { method: "DELETE" })
      toast(`${key.name} is revoked.`)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid max-w-[720px] gap-8">
      {keys.length === 0 ? (
        <p className="text-muted-foreground">No keys yet.</p>
      ) : (
        <ul aria-label="Your API keys" className="divide-y divide-border border-y border-border">
          {keys.map((key) => (
            <li key={key.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{key.name}</p>
                <p className="text-[13px] text-muted-foreground">
                  <code className="font-mono">{key.prefix}…</code>
                  {`, ${key.scope === "read" ? "only looks" : "full access"}, ${key.last_used_at ? `last used ${formatDay(key.last_used_at)}` : "never used"}${key.expires_at ? `, expires ${formatDay(key.expires_at)}` : ""}`}
                </p>
              </div>
              <Button variant="link" aria-label={`Revoke ${key.name}`} disabled={busy} onClick={() => setRevoking(key)}>
                Revoke
              </Button>
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={make} aria-labelledby="new-key" className="grid gap-3">
        <h3 id="new-key" className="font-semibold">New key</h3>
        <div className="flex flex-wrap items-end gap-2.5">
          <label className="grid min-w-[220px] flex-1 gap-1.5">
            Name
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="Deploys from CI" />
          </label>
          <label className="grid gap-1.5">
            Expires
            <Select value={days} onChange={(event) => setDays(event.target.value)}>
              {LASTS.map((l) => <option key={l.days} value={l.days}>{l.label}</option>)}
            </Select>
          </label>
        </div>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={readOnly} onChange={(event) => setReadOnly(event.target.checked)} className="size-4 accent-primary" />
          Only looks: it can read, but not change anything
        </label>
        <div>
          <Button type="submit" variant="primary" disabled={busy || !name.trim()}>Make key</Button>
        </div>
      </form>

      <ConfirmDialog
        open={revoking !== null}
        title={`Revoke ${revoking?.name}?`}
        text="Anything that uses it stops working at once."
        confirm="Revoke"
        danger
        onConfirm={() => {
          const key = revoking
          setRevoking(null)
          if (key) void revoke(key)
        }}
        onClose={() => setRevoking(null)}
      />
      {made && (
        <ShownOnce
          title={`Your key ${made.name}`}
          text={"Copy it now: it isn't shown again. Keep it secret, like a password."}
          value={made.token}
          what="Key"
          onDone={() => (setMade(null), router.refresh())}
        />
      )}
    </div>
  )
}
