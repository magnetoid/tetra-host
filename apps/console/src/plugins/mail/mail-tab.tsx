import Link from "next/link"

import type { HeldMessage, MailDomainDetail, MailSetup } from "@/contract/mail"
import { api } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"

import type { DomainScreenProps } from "../registry"
import { MailDomain } from "./mail-domain"
import { canManage } from "./rules"
import { SetUpMail } from "./set-up-mail"

const SILENT = "Mail can't be reached right now."

type Read =
  | { what: "setup"; setup: MailSetup }
  | { what: "mail"; detail: MailDomainDetail; held: HeldMessage[] }
  | { what: "silent" }

/**
 * A domain's mail: its mailboxes, aliases, DNS and held messages, or the offer to set it up.
 * Mail on a subdomain shows on its zone's page, so a page may have several; `?mail=` picks one.
 */
export async function MailTab({ domain, silent, role, searchParams }: DomainScreenProps) {
  const withMail = domain.mail.map((m) => m.domain_name)
  const choices = [domain.name, ...withMail.filter((name) => name !== domain.name).sort()]
  const chosen = choices.find((name) => name === searchParams.mail)
    ?? (withMail.includes(domain.name) ? domain.name : withMail[0] ?? domain.name)
  const read = silent.includes("Mailcow") ? { what: "silent" as const } : await readMail(chosen, withMail.includes(chosen))
  return (
    <>
      {choices.length > 1 && (
        <nav aria-label="Mail domains" className="mb-6 flex flex-wrap gap-2">
          {choices.map((name) => (
            <Link
              key={name} href={`/domains/${encodeURIComponent(domain.name)}/mail?${new URLSearchParams({ mail: name })}`}
              aria-current={name === chosen ? "page" : undefined}
              className="rounded-md border border-border px-3 py-1.5 wrap-anywhere aria-[current=page]:border-foreground aria-[current=page]:font-medium"
            >
              {name}
            </Link>
          ))}
        </nav>
      )}
      {read.what === "silent" ? (
        <p className="max-w-[760px]">{SILENT} Nothing about the mail of this domain has changed.</p>
      ) : read.what === "setup" ? (
        <SetUpMail domain={chosen} setup={read.setup} canChange={canManage(role)} />
      ) : (
        <MailDomain key={chosen} initial={read.detail} held={read.held} keptHere={domain.zone !== null} canChange={canManage(role)} />
      )}
    </>
  )
}

async function readMail(domain: string, hasMail: boolean): Promise<Read> {
  const name = encodeURIComponent(domain)
  try {
    if (!hasMail) return { what: "setup", setup: await api<MailSetup>(`/mail/domains/${name}/setup`) }
    const [detail, held] = await Promise.all([
      api<MailDomainDetail>(`/mail/domains/${name}`),
      api<HeldMessage[]>(`/mail/quarantine?${new URLSearchParams({ domain })}`),
    ])
    return { what: "mail", detail, held }
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return { what: "silent" }
    throw error
  }
}
