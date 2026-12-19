"use client"

import { useId } from "react"

import { Input } from "@/components/ui/input"

export type PasswordValue = { make: boolean; typed: string }

/** Let the panel make a password, shown once, or type one, which is never shown back. */
export function PasswordChoice({ value, onChange }: { value: PasswordValue; onChange: (value: PasswordValue) => void }) {
  const id = useId()
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1.5 font-medium">Password</legend>
      <label className="flex items-center gap-2">
        <input type="radio" name={id} checked={value.make} onChange={() => onChange({ ...value, make: true })} />
        Make one for me, shown once
      </label>
      <label className="flex items-center gap-2">
        <input type="radio" name={id} checked={!value.make} onChange={() => onChange({ ...value, make: false })} />
        Type one
      </label>
      {!value.make && (
        <Input
          type="password" aria-label="Password" required minLength={8} autoComplete="new-password" value={value.typed}
          className="max-w-72" onChange={(e) => onChange({ ...value, typed: e.target.value })}
        />
      )}
    </fieldset>
  )
}
