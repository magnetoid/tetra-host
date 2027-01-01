"use client"

import * as SwitchPrimitive from "@radix-ui/react-switch"
import { useId, type ComponentProps, type ReactNode } from "react"

import { cn } from "@/lib/cn"

export function Switch({ className, ...props }: ComponentProps<typeof SwitchPrimitive.Root>) {
  return (
    <SwitchPrimitive.Root
      className={cn(
        "inline-flex h-[22px] w-[38px] shrink-0 cursor-pointer items-center rounded-full px-[3px] transition-colors disabled:cursor-default disabled:opacity-50",
        "data-[state=checked]:bg-primary data-[state=unchecked]:bg-muted-foreground/70",
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb className="pointer-events-none block size-4 rounded-full bg-white transition-transform data-[state=checked]:translate-x-4" />
    </SwitchPrimitive.Root>
  )
}

/** A switch with its words beside it. */
export function SwitchField({ label, about, className, ...props }: ComponentProps<typeof SwitchPrimitive.Root> & { label: ReactNode; about?: ReactNode }) {
  const id = useId()
  return (
    <div className={cn("flex items-start gap-3", className)}>
      <Switch id={id} aria-describedby={about ? `${id}-about` : undefined} {...props} />
      <div className="min-w-0 wrap-anywhere">
        <label htmlFor={id}>{label}</label>
        {about && <p id={`${id}-about`} className="text-[13px] text-muted-foreground">{about}</p>}
      </div>
    </div>
  )
}
