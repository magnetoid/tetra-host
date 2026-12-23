"use client"

import * as Dialog from "@radix-ui/react-dialog"

import type { ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"

/** Something the server gives out once, such as a key or a link, until the person says they have it. */
export function ShownOnce({
  title,
  text,
  value,
  what,
  onDone,
  children,
}: {
  title: string
  text: string
  value: string
  /** What the copy button copies, as in "{what} copied." */
  what: string
  onDone: () => void
  /** What to do with it. */
  children?: ReactNode
}) {
  return (
    <Dialog.Root open onOpenChange={(open) => !open && onDone()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content
          role="alertdialog"
          className="pop-in-out fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-32px)] overflow-y-auto w-[calc(100vw-32px)] max-w-[480px] -translate-x-1/2 -translate-y-1/2 rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none"
        >
          <Dialog.Title className="text-base font-semibold wrap-anywhere">{title}</Dialog.Title>
          <Dialog.Description className="mt-1.5 text-muted-foreground">{text}</Dialog.Description>
          <div className="mt-4 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
            <code className="min-w-0 flex-1 font-mono text-[12px] whitespace-pre-wrap wrap-anywhere">{value}</code>
            <CopyButton text={value} what={what} />
          </div>
          {children}
          <div className="mt-5 flex justify-end">
            <Button variant="primary" onClick={onDone}>Done</Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
