"use client"

import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { Dialog } from "@/components/ui/dialog"

/** A password the panel made, shown this once. Closing it forgets it. */
export function ShownOnce({
  title, password, note, onClose,
}: {
  title: string
  password: string
  /** What else to know about the mailbox. */
  note?: string
  onClose: () => void
}) {
  return (
    <Dialog
      open role="alertdialog" title={title} onClose={onClose}
      text="Copy it now and keep it somewhere safe. It isn't shown again: if it's lost, make a new one."
      footer={<Button variant="primary" onClick={onClose}>Done</Button>}
    >
      <div className="mt-4 flex flex-wrap items-center gap-2.5 rounded-lg border border-border px-3.5 py-3">
        <code className="min-w-0 flex-1 font-mono wrap-anywhere">{password}</code>
        <CopyButton text={password} what="password" />
      </div>
      {note && <p className="mt-3 wrap-anywhere">{note}</p>}
    </Dialog>
  )
}
