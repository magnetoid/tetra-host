import Link from "next/link"

import type { MailUsage } from "@/contract/mail"
import type { Provider } from "@/contract/domains"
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
  return <NewMailboxForm domains={domains} domain={domains.find((d) => d === wanted) ?? domains[0]} usage={read.usage} />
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
