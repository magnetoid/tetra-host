"use client"

import { Radio, RadioGroup } from "@/components/ui/choice"
import { AI_APP_MAY, type AiAppMay } from "@/contract/ai-apps"

type Props = { value: AiAppMay; onChange: (may: AiAppMay) => void; only?: readonly AiAppMay[] }

/** What a person lets an AI app do. The same words for a key and for an app that signs in. */
export function AiAppMayChoice({ value, onChange, only }: Props) {
  return (
    <RadioGroup legend="It may" name="may" value={value} onChange={onChange}>
      {AI_APP_MAY.filter(({ may }) => !only || only.includes(may)).map(({ may, label, about }) => (
        <Radio key={may} value={may} label={label} about={about} />
      ))}
    </RadioGroup>
  )
}
