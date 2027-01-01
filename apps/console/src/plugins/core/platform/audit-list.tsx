"use client"

import { ScrollText, SearchX } from "lucide-react"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Cell, Row, Table } from "@/components/ui/table"
import type { AuditPage } from "@/contract/platform"
import { api, download, reasonOf } from "@/lib/api-client"
import { formatExactTime } from "@/lib/format"

type Filter = { action: string; actor: string; account: string }

/** The most the backend puts in a file. */
const FILE_HOLDS = 10_000

const NONE: Filter = { action: "", actor: "", account: "" }
const isSet = (filter: Filter) => Object.values(filter).some(Boolean)

/** An address with the filter's parts that are set. */
function withFilter(path: string, filter: Filter, more: Record<string, string> = {}): string {
  const query = new URLSearchParams([...Object.entries(more), ...Object.entries(filter).filter(([, words]) => words)]).toString()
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
    if (!busy) void load({ action: typed.action.trim(), actor: typed.actor.trim(), account: typed.account.trim() }, [])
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
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2.5">
        <Field label="Action" className="min-w-[180px] flex-1">
          <Input value={typed.action} placeholder="tenant.approve" onChange={(event) => setTyped({ ...typed, action: event.target.value })} />
        </Field>
        <Field label="Person" className="min-w-[180px] flex-1">
          <Input value={typed.actor} placeholder="name@example.com" onChange={(event) => setTyped({ ...typed, actor: event.target.value })} />
        </Field>
        <Field label="Account" className="min-w-[180px] flex-1">
          <Input value={typed.account} placeholder="Northlight Studio" onChange={(event) => setTyped({ ...typed, account: event.target.value })} />
        </Field>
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
        isSet(filter)
          ? <Empty icon={SearchX} title="No events match">Clear the filter to see all of them.</Empty>
          : <Empty icon={ScrollText} title="Nothing has been recorded yet">Changes show up here as people make them.</Empty>
      ) : (
        <Table label="Events" columns={["When", "Person and team", "What"]} className="text-[13px]">
          {events.map((e, i) => (
            <Row key={i} className="gap-y-1 align-top">
              <Cell className="text-muted-foreground tabular-nums @2xl:whitespace-nowrap">
                <time dateTime={e.created_at}>{formatExactTime(e.created_at)}</time>
              </Cell>
              <Cell>
                {e.actor_email}
                {e.through && <span className="block text-muted-foreground">{`Through ${e.through}`}</span>}
                <span className="block text-muted-foreground">{e.team || "No team"}</span>
              </Cell>
              <Cell className="basis-full">
                <code className="font-mono font-medium">{e.action}</code>{" "}
                <span>{e.target}</span>
                {e.details && <span className="block text-muted-foreground">{e.details}</span>}
              </Cell>
            </Row>
          ))}
        </Table>
      )}
      {events.length < total && events.length > 0 && (
        <div><Button onClick={() => load(filter, events)} disabled={busy}>{busy ? "Loading…" : "Show older"}</Button></div>
      )}
    </div>
  )
}
