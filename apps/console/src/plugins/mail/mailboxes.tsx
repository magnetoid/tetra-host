"use client"

import { useId, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Meter } from "@/components/ui/meter"
import type { MailboxChanged, Mailbox, MailDomainDetail } from "@/contract/mail"
import { formatSize } from "@/lib/format"

import { AppPasswords } from "./app-passwords"
import type { Send } from "./mail-domain"
import { MailboxBackups } from "./mailbox-backups"
import { MailboxForm } from "./mailbox-form"
import { PasswordChoice } from "./password-choice"
import { ShownOnce } from "./shown-once"

type Open =
  | { what: "size" | "password" | "apps" | "backups" | "delete"; mailbox: Mailbox }
  | { what: "made"; title: string; password: string; note?: string }
  | null

const path = (username: string) => `/mail/mailboxes/${encodeURIComponent(username)}`

export function Mailboxes({
  detail, canChange, send, readAgain,
}: {
  detail: MailDomainDetail
  canChange: boolean
  send: Send
  readAgain: () => void
}) {
  const [open, setOpen] = useState<Open>(null)
  const [adding, setAdding] = useState(false)
  const { mailboxes } = detail
  const close = () => setOpen(null)
  const switchOn = (address: string) =>
    send("PATCH", path(address), { active: true }, `${address} is switched on.`).catch((error: Error) => toast.error(error.message))
  const madeOne = (title: string, answer: MailboxChanged) => setOpen(answer.password ? { what: "made", title, password: answer.password } : null)

  return (
    <section aria-labelledby="mailboxes">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="mailboxes" className="mr-auto text-base font-semibold">Mailboxes</h2>
        {canChange && !adding && <Button variant="primary" onClick={() => setAdding(true)}>Add mailbox</Button>}
      </div>
      {adding && (
        <AddMailbox
          detail={detail} send={send} onClose={() => setAdding(false)}
          onMade={(address, answer) => {
            setAdding(false)
            madeOne(`The password of ${address}`, answer)
          }}
        />
      )}
      {mailboxes.length === 0 ? <p className="border-t border-border py-4">No mailboxes yet.</p> : (
        <ul aria-labelledby="mailboxes" className="border-t border-border">
          {mailboxes.map((m) => (
            <li key={m.username} aria-label={m.username} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border py-3">
              <div className="min-w-0 flex-[1_1_240px]">
                <div className="font-medium wrap-anywhere">{m.username}</div>
                <div className="text-[13px] text-muted-foreground">
                  {[m.name, `${m.messages} ${m.messages === 1 ? "message" : "messages"}`, !m.active && "Switched off"].filter(Boolean).join(", ")}
                </div>
              </div>
              <div className="w-[200px] max-w-full">
                <div className="mb-1 text-[13px]">{formatSize(m.quota_used_bytes)} of {formatSize(m.quota_bytes)}</div>
                <Meter label={`Space used in ${m.username}`} used={m.quota_used_bytes} of={m.quota_bytes} />
              </div>
              {canChange && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button>Change{" "}<span className="sr-only">{m.username}</span></Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {!m.active && <DropdownMenuItem onSelect={() => switchOn(m.username)}>Switch on</DropdownMenuItem>}
                    <DropdownMenuItem onSelect={() => setOpen({ what: "size", mailbox: m })}>Change size</DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => setOpen({ what: "password", mailbox: m })}>New password</DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => setOpen({ what: "apps", mailbox: m })}>App passwords</DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => setOpen({ what: "backups", mailbox: m })}>Backups</DropdownMenuItem>
                    <DropdownMenuItem className="text-status-err" onSelect={() => setOpen({ what: "delete", mailbox: m })}>Delete</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </li>
          ))}
        </ul>
      )}
      {open?.what === "size" && <ChangeSize mailbox={open.mailbox} send={send} onClose={close} />}
      {open?.what === "password" && (
        <NewPassword
          mailbox={open.mailbox} send={send} onClose={close}
          onMade={(answer) => madeOne(`The new password of ${open.mailbox.username}`, answer)}
        />
      )}
      {open?.what === "apps" && <AppPasswords mailbox={open.mailbox.username} onClose={close} />}
      {open?.what === "backups" && (
        <MailboxBackups
          address={open.mailbox.username} send={send} onEnd={readAgain} onClose={close}
          onMade={(password, note) => setOpen({ what: "made", title: `The new password of ${open.mailbox.username}`, password, note })}
        />
      )}
      {open?.what === "delete" && <DeleteMailbox mailbox={open.mailbox} lastBackup={detail.last_backup_at} send={send} onClose={close} />}
      {open?.what === "made" && <ShownOnce title={open.title} password={open.password} note={open.note} onClose={close} />}
    </section>
  )
}

function AddMailbox({
  detail, send, onClose, onMade,
}: {
  detail: MailDomainDetail
  send: Send
  onClose: () => void
  onMade: (address: string, answer: MailboxChanged) => void
}) {
  return (
    <div className="mb-5">
      <MailboxForm
        domains={[detail.domain]} domain={detail.domain} usage={detail.usage} onClose={onClose}
        onAdd={async (body) => {
          const address = `${body.local_part}@${body.domain}`
          onMade(address, await send<MailboxChanged>("POST", "/mail/mailboxes", body, `${address} is added.`))
        }}
      />
    </div>
  )
}

function ChangeSize({ mailbox, send, onClose }: { mailbox: Mailbox; send: Send; onClose: () => void }) {
  const id = useId()
  const [size, setSize] = useState(String(Number((mailbox.quota_bytes / 1024 ** 3).toFixed(1))))
  const [problem, setProblem] = useState("")
  async function save() {
    try {
      await send("PATCH", path(mailbox.username), { quota_mb: Math.round(Number(size) * 1024) }, "The size is saved.")
      onClose()
    } catch (error) {
      setProblem((error as Error).message)
    }
  }
  return (
    <ConfirmDialog open title={`Size of ${mailbox.username}`} confirm="Save" onConfirm={save} onClose={onClose}>
      <div className="mt-4 grid gap-1.5">
        <label htmlFor={id} className="font-medium">Size in GB</label>
        <Input id={id} type="number" min={0.1} step={0.1} value={size} className="w-28" onChange={(e) => setSize(e.target.value)} />
        <p className="text-[13px] text-muted-foreground">It has {formatSize(mailbox.quota_used_bytes)} of mail now.</p>
      </div>
      {problem && <p role="alert" className="mt-3 text-status-err">{problem}</p>}
    </ConfirmDialog>
  )
}

function NewPassword({
  mailbox, send, onClose, onMade,
}: {
  mailbox: Mailbox
  send: Send
  onClose: () => void
  onMade: (answer: MailboxChanged) => void
}) {
  const [password, setPassword] = useState({ make: true, typed: "" })
  const [problem, setProblem] = useState("")
  async function save() {
    try {
      const answer = await send<MailboxChanged>(
        "PATCH", path(mailbox.username), { password: password.make ? "" : password.typed }, "The new password is set.",
      )
      onMade(answer)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }
  return (
    <ConfirmDialog
      open title={`New password for ${mailbox.username}`}
      text="Mail apps that use the old one stop getting mail until it is changed there too."
      confirm="Set the new password" onConfirm={save} onClose={onClose}
    >
      <div className="mt-4"><PasswordChoice value={password} onChange={setPassword} /></div>
      {problem && <p role="alert" className="mt-3 text-status-err">{problem}</p>}
    </ConfirmDialog>
  )
}

function DeleteMailbox({ mailbox, lastBackup, send, onClose }: { mailbox: Mailbox; lastBackup: string | null; send: Send; onClose: () => void }) {
  const id = useId()
  const [typed, setTyped] = useState("")
  const [problem, setProblem] = useState("")
  async function remove() {
    try {
      await send("DELETE", path(mailbox.username), undefined, `${mailbox.username} is deleted.`)
      onClose()
    } catch (error) {
      setProblem((error as Error).message)
    }
  }
  return (
    <ConfirmDialog
      open danger title={`Delete ${mailbox.username}?`}
      text={`Its messages are deleted with it, ${mailbox.messages} now. ${lastBackup
        ? "Only what is in a backup can be brought back, for as long as backups are kept."
        : "This can't be undone."}`}
      confirm="Delete" disabled={typed.trim().toLowerCase() !== mailbox.username} onConfirm={remove} onClose={onClose}
    >
      <div className="mt-4 grid gap-1.5">
        <label htmlFor={id} className="font-medium">Type the address to delete it</label>
        <Input id={id} autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
      </div>
      {problem && <p role="alert" className="mt-3 text-status-err">{problem}</p>}
    </ConfirmDialog>
  )
}
