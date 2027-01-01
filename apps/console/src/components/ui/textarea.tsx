"use client"

import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

import { useField } from "./field"

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return (
    <textarea
      spellCheck={false}
      className={cn(
        "min-h-20 min-w-0 rounded-md border border-input bg-background px-2.5 py-2 font-mono text-[13px] shadow-xs placeholder:text-muted-foreground disabled:opacity-50 aria-invalid:border-status-err",
        className,
      )}
      {...props}
      {...useField(props)}
    />
  )
}
