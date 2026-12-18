import Link from "next/link"

import type { MailUsage } from "@/contract/mail"
import type { DomainsOverview, Provider } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"

import type { NewItemProps } from "../registry"
import { NewMailboxForm } from "./new-mailbox-form"

type MailAnswer = { providers: Provider[]; domains: { domain_name: string }[] }

const SILENT = "Mail can't be reached right now. Try again in a few minutes."

/** "+ New" Mailbox: on one of the team's mail domains, the one it was opened from if any. */
export async function NewMailbox({ searchParams = {} }: NewItemProps) {
  const read = await readMail()
  if (!read) return <p className="max-w-[760px]">{SILENT}</p>
  const domains = read.domains.map((d) => d.domain_name).sort()
  if (domains.length === 0) {
    return (
      <p className="max-w-[760px]">
        Set up mail on a domain first.{" "}
        <Link href="/domains" className="text-link hover:underline">Go to Domains</Link>
      </p>
    )
  }
  const wanted = searchParams.domain?.toLowerCase()
  return (
    <NewMailboxForm
      domains={domains} domain={domains.find((d) => d === wanted) ?? domains[0]} usage={read.usage} pages={await pagesOf(domains)}
    />
  )
}

/** The Domains page that shows each mail domain: mail on a subdomain is on its zone's page. */
async function pagesOf(domains: string[]): Promise<Record<string, string>> {
  const pages = Object.fromEntries(domains.map((d) => [d, `/domains/${encodeURIComponent(d)}/mail`]))
  try {
    for (const entry of (await api<DomainsOverview>("/domains/overview")).domains) {
      for (const { domain_name } of entry.mail) {
        if (domain_name !== entry.name && domain_name in pages) {
          pages[domain_name] = `/domains/${encodeURIComponent(entry.name)}/mail?${new URLSearchParams({ mail: domain_name })}`
        }
      }
    }
  } catch {
    // Without the overview, each opens its own page, which is right unless it is a subdomain.
  }
  return pages
}

async function readMail(): Promise<(MailAnswer & { usage: MailUsage }) | null> {
  try {
    const [mail, usage] = await Promise.all([api<MailAnswer>("/mail"), api<MailUsage>("/mail/usage")])
    return mail.providers.some((p) => p.name === "Mailcow" && p.status === "degraded") ? null : { ...mail, usage }
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return null
    throw error
  }
}
