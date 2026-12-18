"use client"

import { useRef, useState } from "react"
import { toast } from "sonner"

import { Meter } from "@/components/ui/meter"
import type { HeldMessage, MailDomainDetail } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

import { Aliases } from "./aliases"
import { ForPeople } from "./for-people"
import { Held } from "./held"
import { Mailboxes } from "./mailboxes"
import { MailRecords } from "./mail-records"
import { gb } from "./rules"
import { StopMail } from "./stop-mail"

export type Method = "POST" | "PATCH" | "DELETE"
/** Sends a change, then reads the domain again. Resolves to the answer, or throws the refusal as text. */
export type Send = <T = { message: string }>(method: Method, path: string, body?: object, done?: string) => Promise<T>

/** Everything about one domain's mail. `keptHere` when its DNS is in the team's Cloudflare. */
export function MailDomain({
  initial, held: firstHeld, keptHere, canChange,
}: {
  initial: MailDomainDetail
  held: HeldMessage[]
  keptHere: boolean
  canChange: boolean
}) {
  const [detail, setDetail] = useState(initial)
  const [held, setHeld] = useState(firstHeld)
  const sending = useRef(false)
  const name = encodeURIComponent(detail.domain)

  async function readAgain() {
    try {
      const [fresh, freshHeld] = await Promise.all([
        api<MailDomainDetail>(`/mail/domains/${name}`),
        api<HeldMessage[]>(`/mail/quarantine?${new URLSearchParams({ domain: detail.domain })}`),
      ])
      setDetail(fresh)
      setHeld(freshHeld)
    } catch {
      toast.error("It's saved, but the mail of this domain couldn't be read again. Reload the page.")
    }
  }

  const send: Send = async <T,>(method: Method, path: string, body?: object, done?: string) => {
    if (sending.current) throw new Error("Wait for the change before this one.")
    sending.current = true
    try {
      const answer = await api<T>(path, { method, body })
      if (done) toast(done)
      await readAgain()
      return answer
    } catch (error) {
      throw new Error(reasonOf(error), { cause: error })
    } finally {
      sending.current = false
    }
  }

  const { usage } = detail
  return (
    <div className="grid max-w-[1016px] gap-10">
      <section aria-labelledby="mail-usage">
        <h2 id="mail-usage" className="sr-only">What your plan allows</h2>
        <p className="mb-2">
          {usage.unlimited
            ? `${usage.mailboxes_used} mailboxes, ${gb(usage.storage_mb_used)} given to mailboxes`
            : `${usage.mailboxes_used} of ${usage.mailboxes_limit} mailboxes, ${gb(usage.storage_mb_used).replace(" GB", "")} of ${gb(usage.storage_mb_limit)} given to mailboxes`}
        </p>
        {!usage.unlimited && (
          <Meter label="Mail storage given to mailboxes" used={usage.storage_mb_used} of={usage.storage_mb_limit} className="max-w-[420px]" />
        )}
        <p className="mt-1.5 text-[13px] text-muted-foreground">Counts all mailboxes of your team, on every domain.</p>
      </section>
      <Mailboxes detail={detail} canChange={canChange} send={send} />
      <Aliases detail={detail} canChange={canChange} send={send} />
      <MailRecords detail={detail} keptHere={keptHere} canChange={canChange} send={send} />
      <Held held={held} canChange={canChange} send={send} />
      <ForPeople detail={detail} />
      {canChange && <StopMail domain={detail.domain} />}
    </div>
  )
}
