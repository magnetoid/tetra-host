"use client"

import { OTPInput, type SlotProps } from "input-otp"

import { cn } from "@/lib/cn"

import { useField } from "./field"

const LENGTH = 6
const digits = (text: string) => text.replace(/\D/g, "")

/** The six digits of an authenticator app, with a place for each. It is one input, so a phone can fill it in and it can be pasted. */
export function CodeInput({ value, onChange, onFull, onOther, ...props }: {
  value: string
  onChange: (code: string) => void
  /** All six are there. */
  onFull?: () => void
  /** What was put in can't be such a code, for example a backup code. It gets all of it. */
  onOther?: (text: string) => void
  name?: string
  autoFocus?: boolean
}) {
  return (
    <OTPInput
      {...props} {...useField({})}
      value={value} onComplete={onFull}
      onChange={(text) => (onOther && /\d-/.test(text) ? onOther(text) : onChange(digits(text)))}
      maxLength={LENGTH} inputMode="numeric" autoComplete="one-time-code"
      pasteTransformer={digits}
      onPasteCapture={(event) => {
        const text = event.clipboardData.getData("text").trim()
        if (!onOther || digits(text).length <= LENGTH) return
        // Before the input takes the first six of it.
        event.preventDefault()
        event.stopPropagation()
        onOther(text)
      }}
      // Its own text is hidden by colour, which a page in forced colours would show again over the places.
      className="forced-color-adjust-none"
      containerClassName="flex items-center gap-2"
      render={({ slots }) => (
        <>
          <Places slots={slots.slice(0, 3)} />
          <span aria-hidden="true" className="h-px w-2 bg-muted-foreground" />
          <Places slots={slots.slice(3)} />
        </>
      )}
    />
  )
}

function Places({ slots }: { slots: SlotProps[] }) {
  return (
    <span aria-hidden="true" className="flex">
      {slots.map(({ char, isActive, hasFakeCaret }, i) => (
        <span
          key={i}
          className={cn(
            "grid size-10 place-items-center border-y border-r border-input bg-background text-base shadow-xs first:rounded-l-md first:border-l last:rounded-r-md",
            isActive && "z-10 outline-2 outline-ring",
          )}
        >
          {char ?? (hasFakeCaret && <span className="h-4 w-px animate-breathe bg-foreground" />)}
        </span>
      ))}
    </span>
  )
}

/** Whether all the digits are there. */
export const isFullCode = (code: string) => code.length === LENGTH
