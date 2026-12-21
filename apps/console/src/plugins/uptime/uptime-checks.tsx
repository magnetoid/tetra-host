"use client"

import Link from "next/link"
import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { StatusDot } from "@/components/project/status-dot"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { Uptime, UptimeChange, UptimeCheck } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

const SHOWN_CHANGES = 3

/** A project's uptime checks: add, pause, remove, and take over the team's checks of no project. */
export function UptimeChecks({ project, initial }: { project: string; initial: Uptime }) {
  const [{ checks, unlinked, alertsTo }, setData] = useState(initial)
  const [busy, setBusy] = useState<string | null>(null)
  const [removing, setRemoving] = useState<UptimeCheck | null>(null)
  const base = `/console/projects/${encodeURIComponent(project)}/uptime`

  const replace = (changed: UptimeCheck) =>
    setData((d) => ({ ...d, checks: d.checks.map((c) => (c.id === changed.id ? changed : c)) }))

  async function run(id: string, work: () => Promise<void>) {
    if (busy) return
    setBusy(id)
    try {
      await work()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  const pause = (check: UptimeCheck) =>
    run(check.id, async () => {
      replace(await api<UptimeCheck>(`${base}/${encodeURIComponent(check.id)}`, { method: "PATCH", body: { enabled: !check.enabled } }))
      toast(check.enabled ? `${check.name} is paused.` : `${check.name} is checked again.`)
    })

  const moveHere = (check: UptimeCheck) =>
    run(check.id, async () => {
      const moved = await api<UptimeCheck>(`${base}/${encodeURIComponent(check.id)}/move`, { method: "POST" })
      setData((d) => ({ ...d, checks: [...d.checks, moved], unlinked: d.unlinked.filter((c) => c.id !== check.id) }))
      toast(`${check.name} is now in this project.`)
    })

  const remove = (check: UptimeCheck) =>
    run(check.id, async () => {
      setRemoving(null)
      await api(`${base}/${encodeURIComponent(check.id)}`, { method: "DELETE" })
      setData((d) => ({ ...d, checks: d.checks.filter((c) => c.id !== check.id) }))
      toast(`${check.name} is removed.`)
    })

  return (
    <section>
      <h2 id="uptime-checks" className="mb-1.5 text-base font-semibold">Uptime</h2>
      <p className="mb-[18px] max-w-[560px] text-muted-foreground">
        Each address is opened every minute. When one goes down or comes back, {alertsTo.length ? (
          <>the team's webhooks hear of it: {alertsTo.join(", ")}. </>
        ) : (
          <>the team's webhooks hear of it, but none listens yet. </>
        )}
        <Link href="/settings/notifications" className="text-link hover:underline">Notifications</Link>
      </p>

      {checks.length === 0 ? (
        <p className="text-muted-foreground">No checks in this project yet.</p>
      ) : (
        <ul aria-labelledby="uptime-checks" className="max-w-[720px] border-t border-border">
          {checks.map((check) => (
            <li key={check.id} className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3 border-b border-border py-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 font-medium">
                  <StatusDot tone={toneOf(check)} />
                  <span className="wrap-anywhere">{check.name}</span>
                </div>
                <div className="text-[13px] text-muted-foreground wrap-anywhere">{check.url}</div>
                <div className={`text-[13px] ${check.enabled && check.status === "down" ? "text-status-err" : "text-muted-foreground"}`}>
                  {stateOf(check)}
                </div>
                {check.changes.length > 0 && (
                  <div className="text-[13px] text-muted-foreground">{historyOf(check.changes)}</div>
                )}
              </div>
              <div className="flex gap-2">
                <Button disabled={busy === check.id} onClick={() => pause(check)}>{check.enabled ? "Pause" : "Resume"}</Button>
                <Button variant="danger" disabled={busy === check.id} onClick={() => setRemoving(check)}>Remove</Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <AddCheck base={base} onAdded={(added) => setData((d) => ({ ...d, checks: [...d.checks, added] }))} />

      {unlinked.length > 0 && (
        <section aria-labelledby="uptime-unlinked" className="mt-8 max-w-[720px]">
          <h3 id="uptime-unlinked" className="font-semibold">Checks in no project</h3>
          <p className="mt-1 mb-3 text-muted-foreground">The team made these before checks belonged to projects.</p>
          <ul className="border-t border-border">
            {unlinked.map((check) => (
              <li key={check.id} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
                <div className="mr-auto min-w-0">
                  <div className="font-medium wrap-anywhere">{check.name}</div>
                  <div className="text-[13px] text-muted-foreground wrap-anywhere">{check.url}</div>
                </div>
                <Button disabled={busy === check.id} onClick={() => moveHere(check)}>Move here</Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <ConfirmDialog
        open={removing !== null}
        title={`Remove ${removing?.name ?? ""}?`}
        text="Its history goes with it, and no alerts come for it any more."
        confirm="Remove check"
        danger
        onConfirm={() => removing && remove(removing)}
        onClose={() => setRemoving(null)}
      />
    </section>
  )
}

function AddCheck({ base, onAdded }: { base: string; onAdded: (check: UptimeCheck) => void }) {
  const id = useId()
  const sending = useRef(false)
  const [name, setName] = useState("")
  const [url, setUrl] = useState("")
  const [problem, setProblem] = useState<string | null>(null)

  async function add(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    const address = url.trim()
    if (!/^https?:\/\/\S+/.test(address)) return setProblem("Enter the address, starting with https:// or http://.")
    sending.current = true
    setProblem(null)
    try {
      onAdded(await api<UptimeCheck>(base, { method: "POST", body: { name, url: address } }))
      setName("")
      setUrl("")
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
  }

  return (
    <form noValidate onSubmit={add} aria-labelledby={`${id}-title`} className="mt-6 grid max-w-[560px] gap-[18px]">
      <h3 id={`${id}-title`} className="font-semibold">Add a check</h3>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-url`} className="font-medium">Address</label>
        <Input id={`${id}-url`} value={url} inputMode="url" autoComplete="off" autoCapitalize="none" spellCheck={false}
          placeholder="https://www.example.com" onChange={(event) => setUrl(event.target.value)} />
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input id={`${id}-name`} value={name} autoComplete="off" aria-describedby={`${id}-name-help`}
          onChange={(event) => setName(event.target.value)} />
        <p id={`${id}-name-help`} className="text-[13px] text-muted-foreground">Optional. Without one, the check is named after the address.</p>
      </div>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div><Button type="submit" variant="primary">Add check</Button></div>
    </form>
  )
}

function toneOf(check: UptimeCheck) {
  if (!check.enabled || check.status === "unknown") return "off" as const
  return check.status === "up" ? ("ok" as const) : ("error" as const)
}

function stateOf(check: UptimeCheck): string {
  if (!check.enabled) return "Paused"
  if (check.status === "unknown" || !check.checkedAt) return "Not checked yet"
  const word = check.status === "up" ? "Up" : "Down"
  const detail = check.status === "down" && check.detail ? `: ${check.detail}` : ""
  return `${word}${detail}, checked ${formatDayTime(check.checkedAt)}`
}

/** "Came back 18 Dec, 10:08. Went down 18 Dec, 10:02. First checked 9 Dec, 21:02." */
function historyOf(changes: UptimeChange[]): string {
  return changes
    .slice(0, SHOWN_CHANGES)
    .map((c, n) => {
      const word = c.status === "down" ? "Went down" : n === changes.length - 1 ? "First checked" : "Came back"
      return `${word} ${formatDayTime(c.at)}`
    })
    .join(". ")
}
