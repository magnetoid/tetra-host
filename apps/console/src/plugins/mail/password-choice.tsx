"use client"

import { Radio, RadioGroup } from "@/components/ui/choice"
import { Input } from "@/components/ui/input"

export type PasswordValue = { make: boolean; typed: string }

/** Let the panel make a password, shown once, or type one, which is never shown back. */
export function PasswordChoice({ value, onChange }: { value: PasswordValue; onChange: (value: PasswordValue) => void }) {
  return (
    <RadioGroup legend="Password" value={value.make ? "make" : "type"} onChange={(how) => onChange({ ...value, make: how === "make" })}>
      <Radio value="make" label="Make one for me, shown once" />
      <Radio value="type" label="Type one" />
      {!value.make && (
        <Input
          type="password" aria-label="Password" required minLength={8} autoComplete="new-password" value={value.typed}
          className="max-w-72" onChange={(e) => onChange({ ...value, typed: e.target.value })}
        />
      )}
    </RadioGroup>
  )
}
