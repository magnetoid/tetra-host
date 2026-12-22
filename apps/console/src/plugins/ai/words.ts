import type { AiKey, AiKeyMade } from "@/contract/projects"

/** Whole dollars as they are, others with cents: "$20", "$6.40". */
export const dollars = (amount: number) => (Number.isInteger(amount) ? `$${amount}` : `$${amount.toFixed(2)}`)

/** "$6.40 of $20 this month", or why that isn't known. */
export function spendingOf(key: Pick<AiKey, "used" | "limit" | "known">): string {
  if (!key.known) return "OpenRouter didn't answer, so its use isn't known now."
  const used = `$${key.used.toFixed(2)}`
  return key.limit === null ? `${used} this month, no limit` : `${used} of ${dollars(key.limit)} this month`
}

/** The key and where apps send it, as one text to copy. */
export const keyText = ({ secret, baseUrl }: AiKeyMade) =>
  [`Key: ${secret}`, `Base address: ${baseUrl}`, "Models: https://openrouter.ai/models"].join("\n")
