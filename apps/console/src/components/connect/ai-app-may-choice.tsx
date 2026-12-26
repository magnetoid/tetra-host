"use client"

import { AI_APP_MAY, type AiAppMay } from "@/contract/ai-apps"

type Props = { value: AiAppMay; onChange: (may: AiAppMay) => void; only?: readonly AiAppMay[] }

/** What a person lets an AI app do. The same words for a key and for an app that signs in. */
export function AiAppMayChoice({ value, onChange, only }: Props) {
  return (
    <fieldset className="grid gap-2.5">
      <legend className="mb-1.5 font-medium">It may</legend>
      {AI_APP_MAY.filter(({ may }) => !only || only.includes(may)).map(({ may, label, about }) => (
        <label key={may} className="flex items-start gap-2.5">
          <input
            type="radio" name="may" checked={value === may} onChange={() => onChange(may)}
            className="mt-0.5 size-4 shrink-0 accent-primary"
          />
          <span className="min-w-0">
            {label}
            <span className="block text-[13px] text-muted-foreground">{about}</span>
          </span>
        </label>
      ))}
    </fieldset>
  )
}
