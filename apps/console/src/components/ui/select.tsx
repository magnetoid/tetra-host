"use client"

import { ChevronDown } from "lucide-react"
import { useEffect, useRef, type ComponentProps } from "react"

import { cn } from "@/lib/cn"

import { useField } from "./field"

/** The browser's own choice list, which works the same everywhere, also on a phone. `className` is for its frame. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  const ref = useRef<HTMLSelectElement>(null)
  const atStart = useRef(props.value)
  // A choice made before the page was ready reaches nobody: the list shows it, and the form sends the old one.
  useEffect(() => {
    const list = ref.current
    const known = list && [...list.options].some((option) => option.value === String(atStart.current))
    if (known && list.value !== String(atStart.current)) list.dispatchEvent(new Event("change", { bubbles: true }))
  }, [])
  const field = useField(props)
  return (
    <span className={cn("relative inline-grid min-w-0 has-[select:disabled]:opacity-50", className)}>
      <select
        ref={ref}
        className="h-9 w-full min-w-0 appearance-none truncate rounded-md border border-input bg-background pr-8 pl-2.5 shadow-xs aria-invalid:border-status-err forced-colors:appearance-auto"
        {...props}
        {...field}
      />
      <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-muted-foreground forced-colors:hidden" />
    </span>
  )
}
