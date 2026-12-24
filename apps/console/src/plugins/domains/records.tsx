"use client"

import Link from "next/link"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { DnsAnswer, DnsRecord } from "@/contract/domains"
import { api, reasonOf } from "@/lib/api-client"

import { KINDS, RecordForm, type RecordChange } from "./record-form"
import { ZoneFile } from "./zone-file"

type Open = { what: "new" } | { what: "file" } | { what: "edit"; record: DnsRecord } | null

const NOT_READ = "The DNS records couldn't be read."

/** Every record of a domain whose DNS is kept at Cloudflare. `initial` is null when they couldn't be read. */
export function Records({
  zone,
  domain,
  initial,
  canChange,
}: {
  zone: string
  domain: string
  initial: DnsRecord[] | null
  canChange: boolean
}) {
  const base = `/dns/zones/${encodeURIComponent(zone)}`
  const sending = useRef(false)
  const [records, setRecords] = useState(initial)
  const [open, setOpen] = useState<Open>(null)
  const [removing, setRemoving] = useState<DnsRecord | null>(null)
  const [query, setQuery] = useState("")
  const [type, setType] = useState("")

  /** What Cloudflare has now, not what was read a moment ago. */
  async function readAgain() {
    const answer = await api<DnsAnswer>(`/dns?${new URLSearchParams({ zone, refresh: "1" })}`)
    if (answer.providers.some((p) => p.status === "degraded")) throw new Error(NOT_READ)
    setRecords(answer.records)
    // The next try is about the record as it is now. What was typed stays.
    setOpen((now) => {
      const fresh = now?.what === "edit" && answer.records.find((r) => r.id === now.record.id)
      return fresh ? { what: "edit", record: fresh } : now
    })
  }

  /** Null when it worked, else the reason why it didn't. The list is read again either way. */
  async function send(method: "POST" | "PUT" | "DELETE", path: string, done: string | null, body?: object): Promise<string | null> {
    if (sending.current) return null
    sending.current = true
    let refusal: string | null = null
    try {
      const { message } = await api<{ message: string }>(base + path, { method, body })
      setOpen(null)
      toast(done ?? message)
    } catch (error) {
      refusal = reasonOf(error)
    }
    try {
      await readAgain()
    } catch {
      // A refusal says enough. A change that worked must not look as if nothing happened.
      if (refusal === null) toast.error("It's saved, but the list couldn't be read again. Reload the page.")
    }
    sending.current = false
    return refusal
  }

  const save = (change: RecordChange, record?: DnsRecord) =>
    record
      ? send("PUT", `/records/${encodeURIComponent(record.id)}`, "The record is saved.", { ...change, was: seen(record) })
      : send("POST", "/records", "The record is added.", change)

  async function remove() {
    const record = removing!
    setRemoving(null)
    const refusal = await send("DELETE", `/records/${encodeURIComponent(record.id)}`, "The record is deleted.")
    if (refusal) toast.error(refusal)
  }

  if (!records) {
    return (
      <section>
        <p className="mb-4">{NOT_READ} Nothing about them has changed.</p>
        <Button onClick={() => void readAgain().catch(() => toast.error(NOT_READ))}>Try again</Button>
      </section>
    )
  }
  const wanted = query.trim().toLowerCase()
  const shown = records
    .filter((r) => (!type || r.type === type) && `${r.name}\n${r.content}`.toLowerCase().includes(wanted))
    .sort((a, b) => order(a, domain).localeCompare(order(b, domain)))
  return (
    <section aria-labelledby="records">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h2 id="records" className="mr-auto text-base font-semibold">DNS records</h2>
        <Button onClick={() => setOpen({ what: "file" })}>Zone file</Button>
        {canChange && <Button variant="primary" onClick={() => setOpen({ what: "new" })}>Add record</Button>}
      </div>
      {/* Above the list and not inside it, so that it stays when its record is gone from there. */}
      {open?.what === "new" && <RecordForm domain={domain} onSave={save} onClose={() => setOpen(null)} />}
      {open?.what === "edit" && (
        <RecordForm
          key={open.record.id} domain={domain} record={open.record}
          onSave={(change) => save(change, open.record)} onClose={() => setOpen(null)}
        />
      )}
      {open?.what === "file" && (
        <ZoneFile
          base={base} domain={domain} canChange={canChange} onClose={() => setOpen(null)}
          onImport={(bind) => send("POST", "/import", null, { bind })}
        />
      )}
      {records.length === 0 ? <p className="border-t border-border py-4">No records yet.</p> : (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            <Input
              type="search" aria-label="Find a record" placeholder="Find a record" value={query} className="w-full max-w-64"
              onChange={(event) => setQuery(event.target.value)}
            />
            <Select aria-label="Type" value={type} onChange={(event) => setType(event.target.value)}>
              <option value="">All types</option>
              {[...new Set(records.map((r) => r.type))].sort().map((t) => <option key={t}>{t}</option>)}
            </Select>
          </div>
          <ul aria-labelledby="records" className="border-t border-border">
            {shown.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-border py-3">
                <div className="w-14 shrink-0 font-medium">{r.type}</div>
                <div className="min-w-0 flex-[1_1_260px]">
                  <div className="font-medium wrap-anywhere">{r.name}</div>
                  <div className="line-clamp-3 font-mono text-[13px] wrap-anywhere text-muted-foreground">{r.content}</div>
                  {noteOn(r) && <div className="text-[13px] text-muted-foreground">{noteOn(r)}</div>}
                  {r.use && (
                    <div className="text-[13px] wrap-anywhere">
                      {r.use.path ? <Link href={r.use.path} className="text-link hover:underline">{r.use.label}</Link> : r.use.label}
                    </div>
                  )}
                </div>
                {canChange && (
                  <div className="flex gap-2">
                    {r.type in KINDS && (
                      <Button aria-label={`Edit ${r.type} ${r.name}`} onClick={() => setOpen({ what: "edit", record: r })}>Edit</Button>
                    )}
                    <Button variant="danger" aria-label={`Delete ${r.type} ${r.name}`} onClick={() => setRemoving(r)}>Delete</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
          <p role="status" className="py-3.5 text-[13px] text-muted-foreground">
            {shown.length === 0 ? "No record matches that." : shown.length === records.length
              ? `${records.length} ${records.length === 1 ? "record" : "records"}`
              : `${shown.length} of ${records.length} records`}
          </p>
        </>
      )}
      <ConfirmDialog
        open={removing !== null}
        title={`Delete the ${removing?.type} record of ${removing?.name}?`}
        text="What uses it stops working within minutes. To get it back you add it again."
        confirm="Delete"
        danger
        onConfirm={remove}
        onClose={() => setRemoving(null)}
      >
        <p className="mt-3 line-clamp-4 font-mono text-[13px] wrap-anywhere">{removing?.content}</p>
      </ConfirmDialog>
    </section>
  )
}

/** With it the backend refuses to write over somebody else's change. */
const seen = ({ type, name, content, ttl, proxied, priority }: DnsRecord) => ({ type, name, content, ttl, proxied, priority })

/** The domain itself first, then its names from A to Z. */
const order = (r: DnsRecord, domain: string) => `${r.name === domain ? 0 : 1} ${r.name} ${r.type} ${r.content}`

const noteOn = (r: DnsRecord) =>
  [r.priority !== null && `Priority ${r.priority}`, r.proxied && "Through Cloudflare"].filter(Boolean).join(", ")
