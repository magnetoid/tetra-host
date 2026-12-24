"use client"

import { useEffect, useRef, type ComponentProps } from "react"

import { cn } from "@/lib/cn"

/** The browser's own choice list, which works the same everywhere, also on a phone. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  const ref = useRef<HTMLSelectElement>(null)
  const atStart = useRef(props.value)
  // A choice made before the page was ready reaches nobody: the list shows it, and the form sends the old one.
  useEffect(() => {
    const list = ref.current
    const known = list && [...list.options].some((option) => option.value === String(atStart.current))
    if (known && list.value !== String(atStart.current)) list.dispatchEvent(new Event("change", { bubbles: true }))
  }, [])
  return (
    <select
      ref={ref}
      className={cn("h-9 min-w-0 rounded-md border border-border bg-background px-2", className)}
      {...props}
    />
  )
}
