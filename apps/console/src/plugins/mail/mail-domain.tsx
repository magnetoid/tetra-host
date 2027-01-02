"use client"

import { useCallback, useRef, useState } from "react"
import { toast } from "sonner"

import type { Capabilities } from "@/contract/plugins"
import { api, reasonOf } from "@/lib/api-client"

import { Aliases } from "./aliases"
import { DeletedMailboxes } from "./deleted-mailboxes"
import { ForPeople } from "./for-people"
import { Held } from "./held"
import { LastBackup } from "./last-backup"
import { Mailboxes } from "./mailboxes"
import { MailRecords } from "./mail-records"
import { readMailOf, type MailOfDomain } from "./read-mail"
import { canManage, looksAfterMail } from "./rules"
import { StopMail } from "./stop-mail"
import { UsageLine } from "./usage-line"

export type Method = "POST" | "PATCH" | "DELETE"
/** Sends a change, then reads the domain again. Resolves to the answer, or throws the refusal as text. */
export type Send = <T = { message: string }>(method: Method, path: string, body?: object, done?: string) => Promise<T>

/** Everything about one domain's mail. `keptHere` when its DNS is in the team's Cloudflare. */
export function MailDomain({
  initial, keptHere, person,
}: {
  initial: MailOfDomain
  keptHere: boolean
  person: Capabilities["person"]
}) {
  const [{ detail, held, backups }, setMail] = useState(initial)
  const canChange = looksAfterMail(person)
  const canSetUp = canManage(person.role)
  const sending = useRef(false)

  const { domain } = initial.detail
  const readAgain = useCallback(async () => {
    try {
      setMail(await readMailOf(domain, api))
    } catch {
      toast.error("It's saved, but the mail of this domain couldn't be read again. Reload the page.")
    }
  }, [domain])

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

  return (
    <div className="grid gap-10">
      <section aria-labelledby="mail-usage">
        <h2 id="mail-usage" className="sr-only">{detail.usage ? "What your plan allows" : "Backups of mail"}</h2>
        {detail.usage && <UsageLine usage={detail.usage} />}
        <p className="mt-2 text-[13px] text-muted-foreground"><LastBackup backups={backups} role={person.role} /></p>
      </section>
      <Mailboxes detail={detail} canChange={canChange} send={send} readAgain={readAgain} />
      {canChange && <DeletedMailboxes deleted={backups.deleted} send={send} readAgain={readAgain} />}
      <Aliases detail={detail} canChange={canChange} send={send} />
      <MailRecords detail={detail} keptHere={keptHere} canChange={canSetUp} send={send} />
      <Held held={held} canChange={canChange} send={send} />
      <ForPeople detail={detail} />
      {canSetUp && <StopMail domain={detail.domain} />}
    </div>
  )
}
