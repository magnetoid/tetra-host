"use client"

import { Check } from "lucide-react"
import { createContext, use, useId, type ComponentProps, type ReactNode } from "react"

import { cn } from "@/lib/cn"

import { FieldSet } from "./field"

type Words = { label: ReactNode; about?: ReactNode }

/** The browser's own input, so it is sent with its form and works before the script has loaded. Only its look is ours. */
function Choice({ label, about, className, children, ...props }: Omit<ComponentProps<"input">, "about"> & Words) {
  const id = useId()
  return (
    <label className={cn("flex w-fit max-w-full items-start gap-2.5", props.disabled ? "opacity-50" : "cursor-pointer", className)}>
      <span className="relative mt-[2.5px] size-4 shrink-0">
        <input
          aria-labelledby={`${id}-label`}
          aria-describedby={about ? `${id}-about` : undefined}
          className={cn(
            "peer block size-4 cursor-[inherit] appearance-none border border-muted-foreground bg-background shadow-xs checked:border-primary checked:bg-primary forced-colors:appearance-auto",
            props.type === "radio" ? "rounded-full" : "rounded-sm",
          )}
          {...props}
        />
        {children}
      </span>
      <span className="min-w-0 wrap-anywhere">
        <span id={`${id}-label`}>{label}</span>
        {about && <span id={`${id}-about`} className="block text-[13px] text-muted-foreground">{about}</span>}
      </span>
    </label>
  )
}

const MARK = "pointer-events-none absolute opacity-0 peer-checked:opacity-100 forced-colors:hidden"

export function Checkbox(props: Omit<ComponentProps<"input">, "about"> & Words) {
  return (
    <Choice {...props} type="checkbox">
      <Check aria-hidden="true" strokeWidth={3} className={cn(MARK, "inset-0.5 size-3 text-primary-foreground")} />
    </Choice>
  )
}

const Chosen = createContext<{ name: string; value: string; onChange: (value: string) => void } | null>(null)

/** One of a few choices, all in sight. */
export function RadioGroup<T extends string>({ legend, value, onChange, name, help, className, children }: {
  legend: ReactNode; value: T; onChange: (value: T) => void; name?: string; help?: ReactNode; className?: string; children: ReactNode
}) {
  const made = useId()
  return (
    <FieldSet legend={legend} help={help} className={className}>
      <Chosen value={{ name: name ?? made, value, onChange: onChange as (value: string) => void }}>{children}</Chosen>
    </FieldSet>
  )
}

export function Radio({ value, ...words }: { value: string; disabled?: boolean; className?: string } & Words) {
  const group = use(Chosen)
  if (!group) throw new Error("A Radio stands in a RadioGroup.")
  return (
    <Choice {...words} type="radio" name={group.name} value={value} checked={group.value === value} onChange={() => group.onChange(value)}>
      <span aria-hidden="true" className={cn(MARK, "inset-[5px] size-1.5 rounded-full bg-primary-foreground")} />
    </Choice>
  )
}
