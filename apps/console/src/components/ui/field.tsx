"use client"

import { createContext, use, useId, type ReactNode } from "react"

import { cn } from "@/lib/cn"

import { Problem } from "./alert"

type Given = { id?: string; describedBy: string[]; invalid: boolean }
type Own = { id?: string; "aria-label"?: string; "aria-labelledby"?: string; "aria-describedby"?: string; "aria-invalid"?: React.AriaAttributes["aria-invalid"] }

const FieldContext = createContext<Given | null>(null)

/** What a control takes from the `Field` around it. What it has itself goes first. One with a name of its own isn't the field's. */
export function useField(own: Own): Own {
  const given = use(FieldContext)
  const { id, "aria-describedby": by, "aria-invalid": invalid } = own
  if (!given || own["aria-label"] || own["aria-labelledby"]) return { id, "aria-describedby": by, "aria-invalid": invalid }
  return {
    id: id ?? given.id,
    "aria-describedby": [by, ...given.describedBy].filter(Boolean).join(" ") || undefined,
    "aria-invalid": invalid ?? (given.invalid || undefined),
  }
}

/** For something beside a control that says more about it, such as a unit. */
export function AlsoDescribedBy({ id, children }: { id: string; children: ReactNode }) {
  const given = use(FieldContext)
  const now = { id: given?.id, describedBy: [...(given?.describedBy ?? []), id], invalid: given?.invalid ?? false }
  return <FieldContext value={now}>{children}</FieldContext>
}

/** One control with its name, and what helps to fill it in. They are joined for screen readers. */
export function Field({ label, optional = false, help, problem, hideLabel = false, id: given, className, children }: {
  label: ReactNode
  optional?: boolean
  help?: ReactNode
  /** What is wrong with this one. What is wrong with the whole form goes in a `Problem` above its button. */
  problem?: ReactNode
  /** Only for screen readers, where the place says what it is. */
  hideLabel?: boolean
  /** Of the control. */
  id?: string
  className?: string
  children: ReactNode
}) {
  const made = useId()
  const id = given ?? made
  const describedBy = [help && `${id}-help`, problem && `${id}-problem`].filter((part): part is string => !!part)
  return (
    <div className={cn("grid min-w-0 content-start gap-1.5", className)}>
      <div className={cn("font-medium", hideLabel && "sr-only")}>
        <label htmlFor={id}>{label}</label>
        {optional && <span className="font-normal text-muted-foreground"> (optional)</span>}
      </div>
      <FieldContext value={{ id, describedBy, invalid: !!problem }}>{children}</FieldContext>
      {help && <div id={`${id}-help`} className="text-[13px] wrap-anywhere text-muted-foreground">{help}</div>}
      <Problem id={`${id}-problem`} className="text-[13px]">{problem}</Problem>
    </div>
  )
}

/** Some controls under one name. */
export function FieldSet({ legend, help, className, children }: {
  legend: ReactNode; help?: ReactNode; className?: string; children: ReactNode
}) {
  const id = useId()
  return (
    <fieldset aria-describedby={help ? id : undefined} className={cn("grid min-w-0 gap-2.5", className)}>
      <legend className="mb-2 font-medium">{legend}</legend>
      {help && <p id={id} className="-mt-1.5 text-[13px] text-muted-foreground">{help}</p>}
      {children}
    </fieldset>
  )
}
