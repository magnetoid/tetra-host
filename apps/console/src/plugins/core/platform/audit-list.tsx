"use client"

import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { AuditPage } from "@/contract/platform"
import { api, download, reasonOf } from "@/lib/api-client"
import { formatExactTime } from "@/lib/format"

type Filter = { action: string; actor: string }

/** The most the backend puts in a file. */
const FILE_HOLDS = 10_000

const NONE: Filter = { action: "", actor: "" }
const isSet = ({ action, actor }: Filter) => action !== "" || actor !== ""

/** An address with the filter's parts that are set. */
function withFilter(path: string, { action, actor }: Filter, more: Record<string, string> = {}): string {
  const query = new URLSearchParams({ ...more, ...(action && { action }), ...(actor && { actor }) }).toString()
  return query ? `${path}?${query}` : path
}

export function AuditList({ first }: { first: AuditPage }) {
  const [{ events, total }, setShown] = useState<Pick<AuditPage, "events" | "total">>(first)
  /** What the list shows. `typed` may be ahead of it. */
  const [filter, setFilter] = useState(NONE)
  const [typed, setTyped] = useState(NONE)
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(false)

  async function load(next: Filter, before: AuditPage["events"]) {
    setBusy(true)
    try {
      const page = await api<AuditPage>(withFilter("/audit", next, { limit: "50", offset: String(before.length) }))
      setShown({ events: [...before, ...page.events], total: page.total })
      setFilter(next)
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy) void load({ action: typed.action.trim(), actor: typed.actor.trim() }, [])
  }

  async function save() {
    setSaving(true)
    try {
      await download(withFilter("/api/audit-export", filter), "audit-log.csv")
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setSaving(false)
    }
  }

  function clear() {
    setTyped(NONE)
    void load(NONE, [])
  }

  return (
    <div className="grid max-w-[860px] gap-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2.5">
        <label className="grid min-w-[180px] flex-1 gap-1.5">
          Action
          <Input value={typed.action} placeholder="tenant.approve" onChange={(event) => setTyped({ ...typed, action: event.target.value })} />
        </label>
        <label className="grid min-w-[180px] flex-1 gap-1.5">
          Person
          <Input value={typed.actor} placeholder="name@example.com" onChange={(event) => setTyped({ ...typed, actor: event.target.value })} />
        </label>
        <Button type="submit" disabled={busy}>Filter</Button>
        {isSet(filter) && <Button onClick={clear} disabled={busy}>Clear</Button>}
      </form>

      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p role="status" className="text-muted-foreground">{`${total.toLocaleString("en-US")} ${total === 1 ? "event" : "events"}`}</p>
        <div className="flex flex-wrap items-baseline gap-x-3">
          {total > FILE_HOLDS && <span className="text-[13px] text-muted-foreground">The file holds the newest 10,000.</span>}
          <Button variant="link" onClick={save} disabled={saving}>Download as CSV</Button>
        </div>
      </div>

      {events.length === 0 ? (
        <p className="text-muted-foreground">
          {isSet(filter) ? "No events match. Clear the filter to see all of them." : "Nothing has been recorded yet."}
        </p>
      ) : (
        <ul aria-label="Events" className="divide-y divide-border border-y border-border">
          {events.map((e, i) => (
            <li key={i} className="grid gap-1 py-2.5">
              <p className="flex flex-wrap gap-x-3 text-[13px] text-muted-foreground">
                <time dateTime={e.created_at} className="tabular-nums">{formatExactTime(e.created_at)}</time>
                <span className="wrap-anywhere">{e.actor_email}</span>
                <span className="wrap-anywhere">{e.team || "No team"}</span>
              </p>
              <p className="flex flex-wrap items-baseline gap-x-3 wrap-anywhere">
                <code className="font-mono text-[13px]">{e.action}</code>
                <span className="min-w-0">{e.target}</span>
                {e.details && <span className="min-w-0 text-muted-foreground">{e.details}</span>}
              </p>
            </li>
          ))}
        </ul>
      )}
      {events.length < total && events.length > 0 && (
        <div><Button onClick={() => load(filter, events)} disabled={busy}>{busy ? "Loading…" : "Show older"}</Button></div>
      )}
    </div>
  )
}
