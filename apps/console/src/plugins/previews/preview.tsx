"use client"

import type { ComponentProps, ReactNode, Ref } from "react"
import { toast } from "sonner"

import { Alert } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Dialog } from "@/components/ui/dialog"

/** The frame of every planned screen. It says first that nothing here counts. */
export function Preview({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <section className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <div>
        <h2 className="mb-1.5 text-base font-semibold">{title}</h2>
        <p className="text-muted-foreground">{text}</p>
      </div>
      <Alert tone="info" title="Preview" label="Preview">
        Everything here is an invented example. You can try it, but nothing is saved and nothing changes.
      </Alert>
      {children}
    </section>
  )
}

/** A window of a planned screen. It covers what the page says about itself, so it says it again. */
export function PreviewDialog({ confirm, danger = false, disabled, onConfirm, children, ...window }: Omit<ComponentProps<typeof Dialog>, "beside" | "footer"> & {
  confirm: string; danger?: boolean; disabled?: boolean; onConfirm: () => void
}) {
  return (
    <Dialog
      {...window} beside={<Badge tone="live">Preview</Badge>}
      footer={<><Button onClick={window.onClose}>Cancel</Button><Button variant={danger ? "danger" : "primary"} disabled={disabled} onClick={onConfirm}>{confirm}</Button></>}
    >
      <p className="mt-1.5 text-muted-foreground">Only an example. Nothing is saved or sent.</p>
      {children}
    </Dialog>
  )
}

/** A part of a planned screen. `heading` takes the keyboard when what it was on goes away. */
export function Part({ title, text, action, heading, children }: {
  title: string; text?: string; action?: ReactNode; heading?: Ref<HTMLHeadingElement>; children: ReactNode
}) {
  return (
    <Card aria-label={title}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-60">
          <h3 ref={heading} tabIndex={heading ? -1 : undefined} className="font-semibold">{title}</h3>
          {text && <p className="text-[13px] text-muted-foreground">{text}</p>}
        </div>
        {action}
      </div>
      {children}
    </Card>
  )
}

/** A line of a list: what it is, a few words about it, and what stands at its end. */
export function Line({ title, about, children }: { title: ReactNode; about?: ReactNode; children?: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 first:pt-0 last:pb-0">
      <div className="min-w-0 flex-1 basis-52">
        <p className="font-medium wrap-anywhere">{title}</p>
        {about && <p className="text-[13px] wrap-anywhere text-muted-foreground">{about}</p>}
      </div>
      {children}
    </li>
  )
}

export function Lines({ label, children }: { label: string; children: ReactNode }) {
  return <ul aria-label={label} className="divide-y divide-border">{children}</ul>
}

/** What a button that would do something says. */
export const pretend = (what: string) => toast(`Only a preview: ${what}`)
