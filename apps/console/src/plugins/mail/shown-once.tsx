"use client"

import * as Dialog from "@radix-ui/react-dialog"

import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { useGoBack } from "@/components/ui/go-back"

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
  const goBack = useGoBack()
  return (
    <Dialog.Root open onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content
          role="alertdialog"
          {...goBack}
          className="pop-in-out fixed top-1/2 left-1/2 z-50 w-[calc(100vw-32px)] max-w-[440px] -translate-x-1/2 -translate-y-1/2 rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none"
        >
          <Dialog.Title className="text-base font-semibold wrap-anywhere">{title}</Dialog.Title>
          <Dialog.Description className="mt-1.5 text-muted-foreground">
            Copy it now and keep it somewhere safe. It isn't shown again: if it's lost, make a new one.
          </Dialog.Description>
          <div className="mt-4 flex flex-wrap items-center gap-2.5 rounded-lg border border-border px-3.5 py-3">
            <code className="min-w-0 flex-1 font-mono wrap-anywhere">{password}</code>
            <CopyButton text={password} what="password" />
          </div>
          {note && <p className="mt-3 wrap-anywhere">{note}</p>}
          <div className="mt-5 flex justify-end">
            <Button variant="primary" onClick={onClose}>Done</Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
