"use client"

import { useState, type FormEvent } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { SwitchField } from "@/components/ui/switch"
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
        <Field label="Type">
          <Select value={type} autoFocus onChange={(event) => setType(event.target.value)}>
            {Object.keys(KINDS).map((t) => <option key={t}>{t}</option>)}
          </Select>
        </Field>
      )}
      <Field label="Name" help={<>This record is for {whole}. Leave the name empty for the domain itself.</>}>
        <Input
          value={name} autoFocus={!!record} autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="www"
          onChange={(event) => setName(event.target.value)}
        />
      </Field>
      <Field label={kind.label}>
        {type === "TXT" ? (
          <Textarea value={content} placeholder={kind.example} onChange={(event) => setContent(event.target.value)} />
        ) : (
          <Input
            value={content} autoComplete="off" autoCapitalize="none" spellCheck={false}
            placeholder={kind.example} className="font-mono text-[13px]" onChange={(event) => setContent(event.target.value)}
          />
        )}
      </Field>
      {WITH_PRIORITY.has(type) && (
        <Field label="Priority" help="The lowest number is tried first.">
          <Input
            value={priority} inputMode="numeric" autoComplete="off" className="w-28"
            onChange={(event) => setPriority(event.target.value)}
          />
        </Field>
      )}
      {THROUGH_CLOUDFLARE.has(type) && (
        <SwitchField label="Send traffic through Cloudflare" checked={proxied} onCheckedChange={setProxied} />
      )}
      <Problem>{problem}</Problem>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{record ? "Save" : "Add record"}</Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </form>
  )
}
