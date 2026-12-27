"use client"

import { useState } from "react"

import { Button } from "@/components/ui/button"
import type { DeletedMailbox } from "@/contract/mail"
import { formatDayTime } from "@/lib/format"

import type { Send } from "./mail-domain"
import { MailboxBackups } from "./mailbox-backups"
import { ShownOnce } from "./shown-once"

/** `after` is once its password was seen, while its mail still comes. */
type Open = { address: string; password: string; note?: string; after?: boolean } | null

/** Mailboxes that aren't there any more and are still in a backup. */
export function DeletedMailboxes({ deleted, send, readAgain }: { deleted: DeletedMailbox[]; send: Send; readAgain: () => void }) {
  const [open, setOpen] = useState<Open>(null)
  const close = () => setOpen(null)
  // It is in the list no more once it is made again, and its password is still to be shown.
  if (deleted.length === 0 && !open) return null
  return (
    <section aria-labelledby="deleted-mailboxes">
      <h2 id="deleted-mailboxes" className="text-base font-semibold">Deleted mailboxes</h2>
      <p className="mt-1.5 mb-3 text-muted-foreground">These can be brought back for as long as their backups are kept.</p>
      <ul aria-labelledby="deleted-mailboxes" className="border-t border-border">
        {deleted.map(({ address, last_at }) => (
          <li key={address} aria-label={address} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border py-3">
            <div className="min-w-0 flex-[1_1_240px]">
              <div className="font-medium wrap-anywhere">{address}</div>
              <div className="text-[13px] text-muted-foreground">{`Last backup ${formatDayTime(last_at)}`}</div>
            </div>
            <Button onClick={() => setOpen({ address, password: "" })}>Bring back{" "}<span className="sr-only">{address}</span></Button>
          </li>
        ))}
      </ul>
      {open && !open.password && !open.after && (
        <MailboxBackups
          address={open.address} deleted send={send} onClose={close}
          onMade={(password, note) => setOpen({ address: open.address, password, note })}
        />
      )}
      {open?.password && (
        <ShownOnce
          title={`The new password of ${open.address}`} password={open.password} note={open.note}
          onClose={() => setOpen({ address: open.address, password: "", after: true })}
        />
      )}
      {open?.after && (
        <MailboxBackups
          address={open.address} send={send}
          onClose={() => {
            close()
            // Its mail may have come while the password was still on the screen.
            readAgain()
          }}
        />
      )}
    </section>
  )
}
