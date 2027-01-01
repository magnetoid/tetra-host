"use client"

import { useCallback, useEffect, useRef, useState } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Select } from "@/components/ui/select"
import { number } from "@/components/ui/totals"
import type { MailboxBackup, MailboxBackups as Seen, MailboxRestore, MailboxRestoreStarted } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

import type { Send } from "./mail-domain"

const LOOK_AGAIN = 3000

const messages = (count: number) => `${number.format(count)} ${count === 1 ? "message" : "messages"}`
const isBusy = (restore?: MailboxRestore) => restore?.status === "waiting" || restore?.status === "running"
const choice = (b: MailboxBackup) => `${formatDayTime(b.created_at)}, ${messages(b.messages)}`

/** The backups of a mailbox, and bringing one back into a new folder. A deleted mailbox is made again for it. */
export function MailboxBackups({
  address, deleted = false, send, onMade, onEnd, onClose,
}: {
  address: string
  deleted?: boolean
  send: Send
  /** The mailbox was made again, with this password, and what else to know about it. */
  onMade?: (password: string, note: string) => void
  /** Mail came back, or didn't: the mailbox isn't as it was. */
  onEnd?: () => void
  onClose: () => void
}) {
  const base = `/mail/mailboxes/${encodeURIComponent(address)}`
  const [seen, setSeen] = useState<Seen | null>(null)
  const [chosen, setChosen] = useState("")
  const [problem, setProblem] = useState("")
  // Of reading, which is tried again: it says nothing of the mail that comes back.
  const [silent, setSilent] = useState("")
  const [sending, setSending] = useState(false)

  const read = useCallback(
    () => api<Seen>(`${base}/backups`).then((now) => {
      setSeen(now)
      setSilent("")
    }, (error) => setSilent(reasonOf(error))),
    [base],
  )
  useEffect(() => {
    void read()
  }, [read])
  const newest = seen?.restores[0]
  const busy = isBusy(newest)
  // How it went before says nothing of a mailbox that isn't there any more.
  const last = deleted && !busy ? undefined : newest

  const was = useRef(false)
  useEffect(() => {
    if (was.current && !busy) onEnd?.()
    was.current = busy
  }, [busy, onEnd])
  useEffect(() => {
    if (!busy) return
    const timer = setInterval(() => {
      if (!document.hidden) void read()
    }, LOOK_AGAIN)
    return () => clearInterval(timer)
  }, [busy, read])

  const backups = seen?.backups ?? []
  const backup = backups.find((b) => b.id === chosen) ?? backups[0]

  async function bringBack() {
    setProblem("")
    setSending(true)
    try {
      const { password, note } = await send<MailboxRestoreStarted>("POST", `${base}/restore`, { backup_id: backup.id })
      if (password) onMade?.(password, note)
      else await read()
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setSending(false)
    }
  }

  return (
    <Dialog
      open size="middle" title={deleted ? `Bring back ${address}` : `Backups of ${address}`} onClose={onClose}
      text={deleted
        ? "The mailbox is made again with a new password, and its mail is put in a folder named after the backup. Calendars and contacts aren't brought back here."
        : "Mail is put in a new folder, named after the backup, such as “Restored 20 Dec”. Nothing that is there now changes. Calendars and contacts aren't brought back here."}
      footer={
        <>
          <Button onClick={onClose}>Close</Button>
          {backup && <Button variant="primary" disabled={busy || sending} onClick={bringBack}>Bring back</Button>}
        </>
      }
    >
      {seen === null ? !silent && <p className="mt-4">Reading…</p> : !backup ? (
        <p className="mt-4">{seen.ready ? "This mailbox isn't backed up yet." : "Mail isn't backed up yet."}</p>
      ) : (
        <>
          {last && <p role="status" className="mt-4 wrap-anywhere"><Restored restore={last} /></p>}
          <Field label="Bring back mail from" className="mt-4">
            <Select value={backup.id} disabled={busy || sending} onChange={(e) => setChosen(e.target.value)}>
              {backups.map((b) => <option key={b.id} value={b.id}>{choice(b)}</option>)}
            </Select>
          </Field>
        </>
      )}
      {(problem || silent) && <Problem className="mt-3">{problem || silent}</Problem>}
    </Dialog>
  )
}

/** How the last one went. */
function Restored({ restore }: { restore: MailboxRestore }) {
  const { status, folder, backup_at } = restore
  if (status === "waiting") return "Waiting its turn"
  if (status === "running") return backup_at ? `Bringing back mail from ${formatDayTime(backup_at)}` : "Bringing back mail"
  const when = formatDayTime(restore.finished_at ?? restore.created_at)
  if (status === "error") return <span className="text-status-err">{`${when}: ${restore.error}`}</span>
  if (restore.messages === null) return `${when}: the mail is in “${folder}”.`
  return `${when}: ${messages(restore.messages)} ${restore.messages === 1 ? "is" : "are"} in “${folder}”.`
}
