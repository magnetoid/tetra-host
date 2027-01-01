"use client"

import { useId, type ReactNode } from "react"

import { cn } from "@/lib/cn"

import { AlsoDescribedBy } from "./field"

/** An input with something fixed in the same frame, such as the domain of a mailbox or a unit. It is read after the help. */
export function InputGroup({ start, end, className, children }: {
  start?: ReactNode; end?: ReactNode; className?: string; children: ReactNode
}) {
  const id = useId()
  return (
    <div
      className={cn(
        "flex min-h-9 min-w-0 items-center rounded-md border border-input bg-background shadow-xs has-aria-invalid:border-status-err",
        "has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-offset-2 has-[input:focus-visible]:outline-ring",
        "[&_input]:h-[34px] [&_input]:w-full [&_input]:min-w-0 [&_input]:flex-1 [&_input]:border-0 [&_input]:bg-transparent [&_input]:shadow-none [&_input]:outline-none",
        className,
      )}
    >
      <AlsoDescribedBy id={id}>
        {start && <Beside id={id} className="pl-2.5">{start}</Beside>}
        {children}
        {end && <Beside id={start ? undefined : id} className="pr-2.5">{end}</Beside>}
      </AlsoDescribedBy>
    </div>
  )
}

function Beside({ id, className, children }: { id?: string; className: string; children: ReactNode }) {
  return <span id={id} className={cn("max-w-[60%] shrink-0 py-1 wrap-anywhere text-muted-foreground", className)}>{children}</span>
}
