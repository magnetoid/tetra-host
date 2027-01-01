import type { LlmModel } from "@/contract/llm-models"

/** "$3", "$0.30", "$0.0375" for a million tokens. */
export function perMillion(price: number): string {
  const cents = price.toFixed(2)
  return `$${price >= 1 || Number(cents) === price ? cents.replace(/\.00$/, "") : Number(price.toPrecision(3))}`
}

/** "$3 in, $15 out", "Free", or why there is no number. */
export function priceOf({ price_in, price_out, fixed_price, rises, gone, kind }: LlmModel): string {
  if (gone) return "Not available any more"
  if (!fixed_price || price_in === null || price_out === null) return "No fixed price"
  if (price_in === 0 && price_out === 0) return rises ? "Free for short questions" : "Free"
  const from = rises ? "from " : ""
  return kind === "embeddings" ? `${from}${perMillion(price_in)}` : `${from}${perMillion(price_in)} in, ${perMillion(price_out)} out`
}

/** "128K", "1M". */
export function tokens(count: number): string {
  if (!count) return "Unknown"
  return count >= 1_000_000 ? `${Number((count / 1_000_000).toFixed(1))}M` : `${Math.round(count / 1000)}K`
}

const TAKES: Record<string, string> = { image: "Pictures", audio: "Sound", video: "Video", file: "Files" }
const CAN: Record<string, string> = { tools: "Tools", reasoning: "Reasoning", json: "JSON answers" }

/** What it takes besides text, and what it can do. */
export const abilities = ({ takes, can, kind }: LlmModel): string[] => [
  ...(kind === "embeddings" ? ["Embeddings"] : []),
  ...takes.flatMap((t) => TAKES[t] ?? []),
  ...can.flatMap((c) => CAN[c] ?? []),
]

export const ABILITIES = ["Tools", "Reasoning", "JSON answers", "Pictures", "Files", "Sound", "Video", "Embeddings"]

/** The dearest a million tokens may be, on the way in. */
export const PRICES = [["", "Any price"], ["0", "Free"], ["1", "Up to $1"], ["5", "Up to $5"]] as const

export type Wanted = { words: string; maker: string; ability: string; price: string }

export function find(models: LlmModel[], { words, maker, ability, price }: Wanted): LlmModel[] {
  const parts = words.toLowerCase().split(/\s+/).filter(Boolean)
  return models.filter((m) => {
    const text = `${m.name} ${m.maker} ${m.id}`.toLowerCase()
    return parts.every((part) => text.includes(part))
      && (!maker || m.maker === maker)
      && (!ability || abilities(m).includes(ability))
      && (!price || (m.price_in !== null && m.price_in <= Number(price) && (price !== "0" || m.price_out === 0)))
  })
}
