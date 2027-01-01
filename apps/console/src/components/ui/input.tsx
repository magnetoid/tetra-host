"use client"

import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

import { useField } from "./field"

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(
        "h-9 min-w-0 rounded-md border border-input bg-background px-2.5 shadow-xs placeholder:text-muted-foreground disabled:opacity-50 aria-invalid:border-status-err",
        className,
      )}
      {...props}
      {...useField(props)}
    />
  )
}
