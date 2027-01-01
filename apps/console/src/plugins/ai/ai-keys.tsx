"use client"

import Link from "next/link"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputGroup } from "@/components/ui/input-group"
import { Meter } from "@/components/ui/meter"
import type { AiAccess, AiKey } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

import { dollars, spendingOf } from "./words"

/** A project's AI keys: use against the limit, change the limit, pause, revoke, and take over keys of no project. */
export function AiKeys({ project, initial, canChange }: { project: string; initial: AiAccess; canChange: boolean }) {
  const [{ keys, unlinked, configured }, setData] = useState(initial)
  const [busy, setBusy] = useState<string | null>(null)
  const [changing, setChanging] = useState<string | null>(null)
  const [revoking, setRevoking] = useState<AiKey | null>(null)
  const base = `/console/projects/${encodeURIComponent(project)}/ai-access`
  const at = (key: AiKey) => `${base}/${encodeURIComponent(key.hash)}`

  const replace = (changed: AiKey) =>
    setData((d) => ({ ...d, keys: d.keys.map((k) => (k.hash === changed.hash ? changed : k)) }))

  async function run(hash: string, work: () => Promise<void>) {
    if (busy) return
    setBusy(hash)
    try {
      await work()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  const pause = (key: AiKey) =>
    run(key.hash, async () => {
      replace(await api<AiKey>(at(key), { method: "PATCH", body: { disabled: !key.disabled } }))
      toast(key.disabled ? `${key.label} answers again.` : `${key.label} is paused.`)
    })

  const moveHere = (key: AiKey) =>
    run(key.hash, async () => {
      const moved = await api<AiKey>(`${at(key)}/move`, { method: "POST" })
      setData((d) => ({ ...d, keys: [...d.keys, moved], unlinked: d.unlinked.filter((k) => k.hash !== key.hash) }))
      toast(`${key.label} is now in this project.`)
    })

  const revoke = (key: AiKey) =>
    run(key.hash, async () => {
      setRevoking(null)
      await api(at(key), { method: "DELETE" })
      setData((d) => ({ ...d, keys: d.keys.filter((k) => k.hash !== key.hash) }))
      toast(`${key.label} is revoked.`)
    })

  return (
    <section>
      <h2 id="ai-keys" className="mb-1.5 text-base font-semibold">AI access</h2>
      <p className="mb-[18px] max-w-[560px] text-muted-foreground">
        {configured
          ? "Each key lets an app ask AI models, up to its monthly limit. The key itself was shown once, when it was made."
          : "AI access isn't set up on this platform yet. Keys made before still work and cost money."}
      </p>

      {keys.length === 0 ? (
        <p className="text-muted-foreground">No keys in this project yet.</p>
      ) : (
        <ul aria-labelledby="ai-keys" className="border-t border-border">
          {keys.map((key) => (
            <li key={key.hash} className="border-b border-border py-3">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
                <div className="min-w-0 flex-1">
                  <div className="font-medium wrap-anywhere">{key.label}</div>
                  <div className="text-[13px] text-muted-foreground">{spendingOf(key)}</div>
                  {key.known && key.limit !== null && (
                    <Meter label={`${key.label}, used this month`} used={key.used} of={key.limit} className="mt-1.5 max-w-[320px]" />
                  )}
                  {key.disabled && <div className="mt-1 text-[13px] text-muted-foreground">Paused. Apps using it get no answers.</div>}
                </div>
                {canChange && (
                  <div className="flex flex-wrap gap-2">
                    <Button disabled={busy === key.hash || !key.known} onClick={() => setChanging(changing === key.hash ? null : key.hash)}>
                      Change limit
                    </Button>
                    <Button disabled={busy === key.hash || !key.known} onClick={() => pause(key)}>{key.disabled ? "Resume" : "Pause"}</Button>
                    <Button variant="danger" disabled={busy === key.hash} onClick={() => setRevoking(key)}>Revoke</Button>
                  </div>
                )}
              </div>
              {changing === key.hash && (
                <ChangeLimit
                  keyItem={key}
                  path={at(key)}
                  onChanged={(changed) => {
                    replace(changed)
                    setChanging(null)
                    if (changed.limit !== null) toast(`${key.label} may now spend up to ${dollars(changed.limit)} a month.`)
                  }}
                  onCancel={() => setChanging(null)}
                />
              )}
            </li>
          ))}
        </ul>
      )}

      {canChange && configured && (
        <Button asChild className="mt-4">
          <Link href={`/new/ai-access?${new URLSearchParams({ project })}`}>New key</Link>
        </Button>
      )}

      {unlinked.length > 0 && (
        <section aria-labelledby="ai-unlinked" className="mt-8">
          <h3 id="ai-unlinked" className="font-semibold">Keys in no project</h3>
          <p className="mt-1 mb-3 text-muted-foreground">The team made these before keys belonged to projects.</p>
          <ul className="border-t border-border">
            {unlinked.map((key) => (
              <li key={key.hash} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
                <div className="mr-auto min-w-0">
                  <div className="font-medium wrap-anywhere">{key.label}</div>
                  <div className="text-[13px] text-muted-foreground">{spendingOf(key)}</div>
                </div>
                {canChange && <Button disabled={busy === key.hash} onClick={() => moveHere(key)}>Move here</Button>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <ConfirmDialog
        open={revoking !== null}
        title={`Revoke ${revoking?.label ?? ""}?`}
        text="Apps using this key stop getting answers. This can't be undone."
        confirm="Revoke key"
        danger
        onConfirm={() => revoking && revoke(revoking)}
        onClose={() => setRevoking(null)}
      />
    </section>
  )
}

function ChangeLimit({
  keyItem, path, onChanged, onCancel,
}: { keyItem: AiKey; path: string; onChanged: (key: AiKey) => void; onCancel: () => void }) {
  const [limit, setLimit] = useState(String(keyItem.limit ?? ""))
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const amount = Number(limit)
    if (!(amount > 0)) return setProblem("Set a monthly limit above $0.")
    setBusy(true)
    setProblem(null)
    try {
      onChanged(await api<AiKey>(path, { method: "PATCH", body: { limit: amount } }))
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <form noValidate onSubmit={save} className="mt-3 grid max-w-[420px] gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <Field label={<>Monthly limit for {keyItem.label}</>} className="w-full">
          <InputGroup start="$" className="max-w-[160px]">
            <Input inputMode="decimal" value={limit} autoComplete="off" onChange={(event) => setLimit(event.target.value)} />
          </InputGroup>
        </Field>
        <Button type="submit" variant="primary" disabled={busy}>Save</Button>
        <Button type="button" onClick={onCancel}>Cancel</Button>
      </div>
      <Problem>{problem}</Problem>
    </form>
  )
}
