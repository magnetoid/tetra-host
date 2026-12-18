import { CopyButton } from "@/components/ui/copy-button"
import type { MailDomainDetail } from "@/contract/mail"

/** What the people who use the mailboxes need: where webmail is, and what to type into a mail app. */
export function ForPeople({ detail }: { detail: MailDomainDetail }) {
  const { webmail_url: webmail, client_settings: settings } = detail
  if (!webmail && !settings) return null
  const rows: [string, string][] = settings
    ? [
        ["Incoming mail (IMAP)", `${settings.imap_host}, port ${settings.imap_port}, SSL`],
        ["Outgoing mail (SMTP)", `${settings.smtp_host}, port ${settings.smtp_ports.join(" with SSL or ")} with STARTTLS`],
        ["User name", "The whole address, such as ann@" + detail.domain],
      ]
    : []
  return (
    <section aria-labelledby="for-people">
      <h2 id="for-people" className="mb-1 text-base font-semibold">For people using the mailboxes</h2>
      <p className="mb-3 text-muted-foreground">Send them this, with their address and password.</p>
      <dl className="border-t border-border">
        {webmail && (
          <Row label="Webmail">
            <a href={webmail} target="_blank" rel="noreferrer" className="text-link hover:underline wrap-anywhere">Open webmail</a>
            <CopyButton text={webmail} what="webmail address" />
          </Row>
        )}
        {rows.map(([label, text]) => (
          <Row key={label} label={label}>
            <span className="font-mono text-[13px] wrap-anywhere">{text}</span>
            {label !== "User name" && <CopyButton text={text.split(",")[0]} what={`${label} server`} />}
          </Row>
        ))}
      </dl>
    </section>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border py-3">
      <dt className="w-48 text-muted-foreground">{label}</dt>
      <dd className="flex min-w-0 flex-1 flex-wrap items-center gap-3">{children}</dd>
    </div>
  )
}
