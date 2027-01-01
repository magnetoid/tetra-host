"use client"

import type { ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { Dialog } from "@/components/ui/dialog"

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
    <Dialog
      open role="alertdialog" title={title} text={text} onClose={onDone}
      footer={<Button variant="primary" onClick={onDone}>Done</Button>}
    >
      <div className="mt-4 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
        <code className="min-w-0 flex-1 font-mono text-[12px] whitespace-pre-wrap wrap-anywhere">{value}</code>
        <CopyButton text={value} what={what} />
      </div>
      {children}
    </Dialog>
  )
}
