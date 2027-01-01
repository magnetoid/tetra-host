"use client"

import * as Radix from "@radix-ui/react-dialog"
import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

import { useGoBack } from "./go-back"

const SIZES = { small: "max-w-[440px]", middle: "max-w-[520px]", wide: "max-w-[640px]", widest: "max-w-[760px]" }

type WindowProps = {
  open: boolean
  onClose: () => void
  /** Puts the focus back, where that isn't what opened it. */
  onClosed?: () => void
  /** `alertdialog` for what has to be answered. */
  role?: "dialog" | "alertdialog"
  size?: keyof typeof SIZES
  children: ReactNode
}

/**
 * Keeps a window in the part of the page that can be seen while a phone's keyboard is open. The page doesn't get shorter
 * then, so CSS alone can't know. Somebody who zooms in sees less too, and there the window stays as it is.
 */
function stayInSight(window_: HTMLElement | null) {
  const seen = window.visualViewport
  if (!window_ || !seen) return
  const fit = () => {
    if (seen.scale > 1.01) return
    window_.style.setProperty("--seen-height", `${seen.height}px`)
    window_.style.setProperty("--seen-middle", `${seen.offsetTop + seen.height / 2}px`)
  }
  fit()
  seen.addEventListener("resize", fit)
  seen.addEventListener("scroll", fit)
  return () => {
    seen.removeEventListener("resize", fit)
    seen.removeEventListener("scroll", fit)
  }
}

/** The frame of every window over the page. Its head is made with `DialogTitle` and `DialogText`, unless it is a `Dialog`. */
export function DialogWindow({ open, onClose, onClosed, role, size = "small", described = true, className, children }: WindowProps & {
  described?: boolean
  className?: string
}) {
  const { onOpenAutoFocus, onCloseAutoFocus } = useGoBack()
  return (
    <Radix.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Radix.Content
          {...(role && { role })}
          onOpenAutoFocus={onOpenAutoFocus}
          onCloseAutoFocus={onClosed ? (event) => (event.preventDefault(), onClosed()) : onCloseAutoFocus}
          {...(described ? {} : { "aria-describedby": undefined })}
          ref={stayInSight}
          className={cn(
            "pop-in-out fixed top-[var(--seen-middle,50%)] left-1/2 z-50 max-h-[calc(var(--seen-height,100dvh)-32px)] w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none",
            SIZES[size],
            className,
          )}
        >
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  )
}

export const DialogTitle = Radix.Title
export const DialogText = Radix.Description
export const DialogClose = Radix.Close

/** A window with a title, its content, and its buttons, which stay in sight when the rest has to scroll. */
export function Dialog({ title, beside, text, footer, children, ...window }: Omit<WindowProps, "children"> & {
  title: ReactNode
  /** Small things after the title, such as a badge. */
  beside?: ReactNode
  text?: ReactNode
  footer?: ReactNode
  children?: ReactNode
}) {
  return (
    <DialogWindow {...window} described={!!text} className={footer ? "scroll-pb-20 pb-0" : undefined}>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <DialogTitle className="text-base font-semibold wrap-anywhere">{title}</DialogTitle>
        {beside}
      </div>
      {text && <DialogText className="mt-1.5 wrap-anywhere text-muted-foreground">{text}</DialogText>}
      {children}
      {footer && (
        <div className="sticky bottom-0 -mx-5 mt-2 flex flex-wrap justify-end gap-2 bg-popover px-5 pt-3 pb-5">{footer}</div>
      )}
    </DialogWindow>
  )
}
