"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import type { MailboxChanged, MailUsage } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

import { MailboxForm } from "./mailbox-form"
import { UsageLine } from "./usage-line"
import { ShownOnce } from "./shown-once"

/** Adds the mailbox, shows a password the panel made once, then opens the domain's mail. */
export function NewMailboxForm({
  domains, domain, usage, pages,
}: {
  domains: string[]
  domain: string
  usage: MailUsage
  /** Where each domain's mail is shown. */
  pages: Record<string, string>
}) {
  const router = useRouter()
  const [made, setMade] = useState<{ address: string; domain: string; password: string } | null>(null)
  const open = (to: string) => router.push(pages[to] ?? `/domains/${encodeURIComponent(to)}/mail`)

  return (
    <div className="grid max-w-[760px] gap-6">
      <UsageLine usage={usage} />
      <MailboxForm
        domains={domains} domain={domain} usage={usage}
        onAdd={async (body) => {
          let answer: MailboxChanged
          try {
            answer = await api<MailboxChanged>("/mail/mailboxes", { method: "POST", body })
          } catch (error) {
            throw new Error(reasonOf(error), { cause: error })
          }
          const address = `${body.local_part}@${body.domain}`
          toast(`${address} is added.`)
          if (answer.password) setMade({ address, domain: body.domain, password: answer.password })
          else open(body.domain)
        }}
      />
      {made && (
        <ShownOnce
          title={`The password of ${made.address}`} password={made.password}
          onClose={() => {
            setMade(null)
            open(made.domain)
          }}
        />
      )}
    </div>
  )
}
