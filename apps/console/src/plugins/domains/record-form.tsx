"use client"

import { useId, useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import type { DnsRecord } from "@/contract/domains"

import { fullName } from "./rules"

export type RecordChange = Pick<DnsRecord, "type" | "name" | "content" | "ttl" | "priority"> & { proxied: boolean }

/** The types that can be added and changed here, and what their content is. */
export const KINDS: Record<string, { label: string; example: string }> = {
  A: { label: "IPv4 address", example: "192.0.2.1" },
  AAAA: { label: "IPv6 address", example: "2001:db8::1" },
  CNAME: { label: "Leads to", example: "www.example.com" },
  MX: { label: "Mail server", example: "mail.example.com" },
  TXT: { label: "Text", example: "v=spf1 -all" },
  NS: { label: "Name server", example: "ns1.example.com" },
  SRV: { label: "Weight, port and target", example: "5 5060 sip.example.com" },
  CAA: { label: "Flags, tag and value", example: '0 issue "letsencrypt.org"' },
}
const WITH_PRIORITY = new Set(["MX", "SRV"])
const THROUGH_CLOUDFLARE = new Set(["A", "AAAA", "CNAME"])

export function RecordForm({
  domain,
  record,
  onSave,
  onClose,
}: {
  domain: string
  /** The one to change. Its type stays. */
  record?: DnsRecord
  onSave: (change: RecordChange) => Promise<string | null>
  onClose: () => void
}) {
  const id = useId()
  const [type, setType] = useState(record?.type ?? "A")
  const [name, setName] = useState(record?.name ?? "")
  const [content, setContent] = useState(record?.content ?? "")
  const [priority, setPriority] = useState(String(record?.priority ?? 10))
  const [proxied, setProxied] = useState(record?.proxied ?? false)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const kind = KINDS[type]
  const whole = fullName(name, domain)

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!content.trim()) return setProblem(`Fill in "${kind.label}", such as ${kind.example}`)
    const ranked = WITH_PRIORITY.has(type)
    if (ranked && !(/^\d+$/.test(priority.trim()) && Number(priority) <= 65535)) {
      return setProblem("Enter a whole number from 0 to 65535 as the priority.")
    }
    setBusy(true)
    setProblem(null)
    const refusal = await onSave({
      type, name: whole, content: content.trim(), ttl: record?.ttl ?? 1,
      priority: ranked ? Number(priority) : null,
      proxied: THROUGH_CLOUDFLARE.has(type) && proxied,
    })
    setProblem(refusal)
    setBusy(false)
  }

  return (
    <form
      noValidate onSubmit={save} aria-label={record ? `Change the ${type} record of ${record.name}` : "New record"}
      className="mb-5 grid max-w-[640px] gap-3.5 rounded-lg border border-border p-4"
    >
      {record ? <p className="font-medium wrap-anywhere">{type} record of {record.name}</p> : (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-type`} className="font-medium">Type</label>
          <Select id={`${id}-type`} value={type} autoFocus onChange={(event) => setType(event.target.value)}>
            {Object.keys(KINDS).map((t) => <option key={t}>{t}</option>)}
          </Select>
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-name`} className="font-medium">Name</label>
        <Input
          id={`${id}-name`} value={name} autoFocus={!!record} autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="www"
          aria-describedby={`${id}-name-help`} onChange={(event) => setName(event.target.value)}
        />
        <p id={`${id}-name-help`} className="text-[13px] wrap-anywhere text-muted-foreground">
          This record is for {whole}. Leave the name empty for the domain itself.
        </p>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-content`} className="font-medium">{kind.label}</label>
        {type === "TXT" ? (
          <Textarea id={`${id}-content`} value={content} placeholder={kind.example} onChange={(event) => setContent(event.target.value)} />
        ) : (
          <Input
            id={`${id}-content`} value={content} autoComplete="off" autoCapitalize="none" spellCheck={false}
            placeholder={kind.example} className="font-mono text-[13px]" onChange={(event) => setContent(event.target.value)}
          />
        )}
      </div>
      {WITH_PRIORITY.has(type) && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-priority`} className="font-medium">Priority</label>
          <Input
            id={`${id}-priority`} value={priority} inputMode="numeric" autoComplete="off" className="w-28"
            aria-describedby={`${id}-priority-help`} onChange={(event) => setPriority(event.target.value)}
          />
          <p id={`${id}-priority-help`} className="text-[13px] text-muted-foreground">The lowest number is tried first.</p>
        </div>
      )}
      {THROUGH_CLOUDFLARE.has(type) && (
        <div className="flex items-center gap-2.5">
          <Switch id={`${id}-proxied`} checked={proxied} onCheckedChange={setProxied} />
          <label htmlFor={`${id}-proxied`}>Send traffic through Cloudflare</label>
        </div>
      )}
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{record ? "Save" : "Add record"}</Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </form>
  )
}
