"use client"

import Link from "next/link"
import { useState } from "react"

import { Input } from "@/components/ui/input"
import type { DomainEntry } from "@/contract/domains"

const COLUMNS = "wide:grid-cols-[minmax(200px,1.3fr)_minmax(150px,1fr)_minmax(150px,1.2fr)_110px] wide:gap-7"
/** Below this, everything is in view anyway. */
const SEARCH_FROM = 10

export function DomainList({ domains, dnsKnown }: { domains: DomainEntry[]; dnsKnown: boolean }) {
  const [query, setQuery] = useState("")
  const wanted = query.trim().toLowerCase()
  const shown = domains.filter((d) => [d.name, ...d.hostnames.map((h) => h.hostname)].some((name) => name.includes(wanted)))
  return (
    <>
      {domains.length >= SEARCH_FROM && (
        <Input
          type="search" aria-label="Find a domain" placeholder="Find a domain" value={query} className="mb-5 w-full max-w-64"
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      <div aria-hidden="true" className={`hidden px-2 pb-2 text-[13px] text-muted-foreground wide:grid ${COLUMNS}`}>
        <div>Domain</div><div>DNS</div><div>Opens</div><div>Mail</div>
      </div>
      <ul aria-label="Domains" className="rows-arrive border-t border-border">
        {shown.map((d) => (
          <li key={d.name} className={`relative grid grid-cols-[minmax(0,1fr)] gap-1 border-b border-border px-2 py-4 hover:bg-sidebar wide:items-center ${COLUMNS}`}>
            {/* The link covers the whole row. */}
            <Link href={`/domains/${encodeURIComponent(d.name)}`} className="truncate text-[15px] font-semibold after:absolute after:inset-0">{d.name}</Link>
            <div className="text-muted-foreground">{dnsOf(d, dnsKnown)}</div>
            <div className="truncate">{opens(d)}</div>
            <div className="text-muted-foreground">{mailOf(d)}</div>
          </li>
        ))}
      </ul>
      {shown.length === 0 && <p className="px-2 py-6 text-muted-foreground">No domain matches that name.</p>}
    </>
  )
}

function dnsOf({ zone }: DomainEntry, known: boolean): string {
  if (!zone) return known ? "DNS kept elsewhere" : "DNS not known"
  return zone.status === "active" ? "DNS kept here" : "DNS not in use yet"
}

function opens({ hostnames }: DomainEntry): string {
  if (hostnames.length === 0) return "No project yet"
  return [...new Set(hostnames.map((h) => h.service?.project_name ?? h.stack))].join(", ")
}

function mailOf({ mail }: DomainEntry): string {
  if (mail.length === 0) return ""
  const boxes = mail.reduce((sum, m) => sum + m.mailboxes, 0)
  return `${boxes} ${boxes === 1 ? "mailbox" : "mailboxes"}`
}
