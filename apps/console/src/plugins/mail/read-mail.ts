import type { HeldMessage, MailBackups, MailDomainDetail } from "@/contract/mail"

/** What a mail domain's screen shows. */
export type MailOfDomain = { detail: MailDomainDetail; held: HeldMessage[]; backups: MailBackups }

/** Reads it with the `api` of the server or of the browser. */
export async function readMailOf(domain: string, api: <T>(path: string) => Promise<T>): Promise<MailOfDomain> {
  const name = encodeURIComponent(domain)
  const [detail, held, backups] = await Promise.all([
    api<MailDomainDetail>(`/mail/domains/${name}`),
    api<HeldMessage[]>(`/mail/quarantine?${new URLSearchParams({ domain })}`),
    api<MailBackups>(`/mail/domains/${name}/backups`),
  ])
  return { detail, held, backups }
}
