"use client"

import * as Dialog from "@radix-ui/react-dialog"
import type { ReactNode } from "react"

import { Button } from "./button"
import { useGoBack } from "./go-back"

/** Asks before something that stops, removes or changes more than was clicked. */
export function ConfirmDialog({
  open,
  title,
  text,
  confirm,
  danger = false,
  disabled = false,
  onConfirm,
  onClose,
  children,
}: {
  open: boolean
  title: string
  text?: string
  confirm: string
  danger?: boolean
  disabled?: boolean
  onConfirm: () => void
  onClose: () => void
  children?: ReactNode
}) {
  const goBack = useGoBack()
  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content
          role="alertdialog"
          {...goBack}
          {...(text ? {} : { "aria-describedby": undefined })}
          className="pop-in-out fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-32px)] w-[calc(100vw-32px)] max-w-[440px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none"
        >
          <Dialog.Title className="text-base font-semibold wrap-anywhere">{title}</Dialog.Title>
          {text && <Dialog.Description className="mt-1.5 wrap-anywhere text-muted-foreground">{text}</Dialog.Description>}
          {children}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button variant={danger ? "danger" : "primary"} disabled={disabled} onClick={onConfirm}>
              {confirm}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
