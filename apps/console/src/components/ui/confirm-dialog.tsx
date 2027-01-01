"use client"

import type { ReactNode } from "react"

import { Button } from "./button"
import { Dialog } from "./dialog"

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
  return (
    <Dialog
      open={open} role="alertdialog" title={title} text={text} onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant={danger ? "danger" : "primary"} disabled={disabled} onClick={onConfirm}>{confirm}</Button>
        </>
      }
    >
      {children}
    </Dialog>
  )
}
