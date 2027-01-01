/** One AI model. Prices are dollars for a million tokens. */
export type LlmModel = {
  id: string
  name: string
  maker: string
  kind: "chat" | "embeddings"
  about: string
  /** How many tokens a question and its answer may have together. 0 is unknown. */
  context: number
  /** "text", "image", "audio", "file", "video". */
  takes: string[]
  /** "tools", "reasoning", "json". */
  can: string[]
  /** The day it can't be used any more. */
  leaves: string | null
  price_in: number | null
  price_out: number | null
  fixed_price: boolean
  /** Long questions cost more. */
  rises: boolean
  on: boolean
  /** It is on, but isn't there any more. */
  gone: boolean
}

/** The key that models are asked with. It is never given back. `from_server`: it is in the server's settings. */
export type LlmSource = { ends_in: string; from_server: boolean; readable: boolean }

/** `GET /console/llm-models`. Who doesn't manage the models gets only those that are on. */
export type LlmModels = {
  manages: boolean
  /** Whether your account may ask them. */
  usable: boolean
  /** Where apps do. */
  address: string
  /** Why there is no list now, or empty. */
  problem: string
  source: LlmSource | null
  models: LlmModel[]
}

/** An account, and whether it may use the models. `always`: the platform's own. */
export type AiAccount = { account: string; name: string; on: boolean; always: boolean }
