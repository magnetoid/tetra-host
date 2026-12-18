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

/** A domain's mail: its mailboxes, aliases, DNS and held messages, or the offer to set it up. */
export async function MailTab({ domain, silent, role }: DomainScreenProps) {
  const read = silent.includes("Mailcow") ? { what: "silent" as const } : await readMail(domain.name, domain.mail.length > 0)
  if (read.what === "silent") {
    return <p className="max-w-[760px]">{SILENT} Nothing about the mail of this domain has changed.</p>
  }
  if (read.what === "setup") return <SetUpMail domain={domain.name} setup={read.setup} canChange={canManage(role)} />
  return <MailDomain initial={read.detail} held={read.held} keptHere={domain.zone !== null} canChange={canManage(role)} />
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
