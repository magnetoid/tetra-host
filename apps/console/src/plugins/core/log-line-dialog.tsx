"use client"

import * as Dialog from "@radix-ui/react-dialog"
import type { ReactNode } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { cn } from "@/lib/cn"
import { laidOut, type LogRow } from "@/lib/log-lines"

const exact = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  fractionalSecondDigits: 3, hourCycle: "h23", timeZone: "UTC",
})
const local = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })

const BADGES = { error: ["error", "Error"], warning: ["warn", "Warning"], info: ["off", "Info"] } as const

/** One line in full, its JSON laid out, and what was written just before and after it. */
export function LogLineDialog({ row, around, onClose, onClosed }: {
  row: LogRow
  /** The lines around it, this one included. */
  around: LogRow[]
  onClose: () => void
  /** Puts the focus back where it was. */
  onClosed: () => void
}) {
  const [tone, level] = BADGES[row.level]
  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            onClosed()
          }}
          className="pop-in-out fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-32px)] w-[calc(100vw-32px)] max-w-[760px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none"
        >
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <Dialog.Title className="text-base font-semibold">{row.time ? "Log line" : `Line ${row.mark}`.trim()}</Dialog.Title>
            <Badge tone={tone}>{level}</Badge>
            {row.container && <Badge>{row.container}</Badge>}
          </div>
          <Dialog.Description className="mt-1 text-[13px] text-muted-foreground">
            {row.time
              ? `${exact.format(new Date(row.time))} UTC. ${local.format(new Date(row.time))} on your clock.`
              : row.group ?? "Without a time."}
          </Dialog.Description>
          <Pane label="The whole line" className="mt-4 max-h-[45vh] whitespace-pre-wrap wrap-anywhere">
            {laidOut(row.text) ?? row.text}
          </Pane>
          {around.length > 1 && (
            <>
              <h3 className="mt-4 mb-1.5 font-medium">Just before and after</h3>
              <Pane label="Just before and after" className="max-h-60 whitespace-pre">
                {around.map((r) => (
                  <div
                    key={r.key}
                    aria-current={r.key === row.key || undefined}
                    className={cn("-mx-3.5 flex w-max min-w-[calc(100%+28px)] gap-3 px-3.5", r.key === row.key && "bg-white/12")}
                  >
                    <span className="shrink-0 text-code-muted select-none">{r.mark || "–"}</span>
                    <span className={cn(r.level === "error" && "text-code-error", r.level === "warning" && "text-code-warn")}>{r.text}</span>
                  </div>
                ))}
              </Pane>
            </>
          )}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <CopyButton text={row.text} what="Line" />
            <Button variant="primary" onClick={onClose}>Close</Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function Pane({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className={cn("overflow-auto rounded-lg bg-code px-3.5 py-3 font-mono text-[12.5px] leading-[1.7] text-code-foreground", className)}
    >
      {children}
    </div>
  )
}
