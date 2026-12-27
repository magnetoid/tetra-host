import { Cell, Row, Table } from "@/components/ui/table"
import type { MailMessage, MailMessages, MailSetup } from "@/contract/panel-mail"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { formatDayTime } from "@/lib/format"

import { EmailForm } from "./email-form"

const KINDS: Record<string, string> = {
  reset: "Link for a new password",
  invite: "Invitation",
  owner_link: "Invitation for an owner",
  "signup.waiting": "New account waits",
  "account.ready": "Account approved",
  "account.refused": "Account not approved",
  "notice.password": "Password changed",
  "notice.address": "Address changed",
  "notice.second_step": "Second step changed",
}

function stateOf({ status, tries }: MailMessage): string {
  if (status === "sent") return "Sent"
  if (status === "failed") return "Not sent"
  if (tries === 0) return "Waits"
  return tries === 1 ? "Waits, tried once" : `Waits, tried ${tries} times`
}

/** How the panel sends its own email, and what it sent lately. Never the text of a message. */
export async function EmailScreen() {
  const [setup, { messages }, { person }] = await Promise.all([
    api<MailSetup>("/admin/mail"), api<MailMessages>("/admin/mail/messages"), getCapabilities(),
  ])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Email</h2>
      <p className="mb-5 max-w-[640px] text-muted-foreground">
        The panel sends links for a new password, invitations and notices about accounts through this mail server.
        Make a mailbox for it, such as no-reply at your domain, and fill in how to reach it.
      </p>
      <EmailForm setup={setup} own={person.email} />
      <h3 className="mt-10 mb-1.5 font-semibold">Last messages</h3>
      <p className="mb-4 text-muted-foreground">
        The last 50, without their text. A message that can't be sent is tried again for up to a day.
      </p>
      {messages.length === 0 ? (
        <p className="text-muted-foreground">Nothing was sent yet.</p>
      ) : (
        <Table label="Last messages" columns={["When", "To", "What", "State"]}>
          {messages.map((m) => (
            <Row key={m.id}>
              <Cell className="whitespace-nowrap text-muted-foreground">{formatDayTime(m.created_at)}</Cell>
              <Cell>{m.to_address}</Cell>
              <Cell>{KINDS[m.kind] ?? m.kind}</Cell>
              <Cell>
                <span className={m.status === "failed" ? "text-status-err" : undefined}>{stateOf(m)}</span>
                {m.status !== "sent" && m.last_error && (
                  <span className="block text-[13px] text-muted-foreground">The server said: {m.last_error}</span>
                )}
              </Cell>
            </Row>
          ))}
        </Table>
      )}
    </section>
  )
}
