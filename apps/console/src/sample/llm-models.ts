import type { AiAccount, LlmModel, LlmModels, LlmSource } from "@/contract/llm-models"

import { ok, refuse, type Answer } from "./answer"

export type SampleLlm = { source: LlmSource | null; models: LlmModel[]; accounts: AiAccount[] }

const model = (id: string, maker: string, name: string, price: [number, number] | null, more: Partial<LlmModel> = {}): LlmModel => ({
  id, name, maker, kind: "chat", about: `${name} is a model of ${maker} for everyday questions, writing and code.`,
  context: 128_000, takes: ["text"], can: ["tools"], leaves: null, price_in: price?.[0] ?? null, price_out: price?.[1] ?? null,
  fixed_price: price !== null, rises: false, on: false, gone: false, ...more,
})

export const sampleLlm = (): SampleLlm => ({
  accounts: [
    { account: "northlight", name: "Northlight Studio", on: true, always: true },
    { account: "juniper", name: "Juniper Books", on: false, always: false },
  ],
  source: { ends_in: "7f3a", from_server: false, readable: true },
  models: [
    model("anthropic/claude-large-sample", "Anthropic", "Claude Large Sample", [5, 25], { context: 1_000_000, takes: ["text", "image", "file"], can: ["tools", "reasoning", "json"], on: true }),
    model("anthropic/claude-small-sample", "Anthropic", "Claude Small Sample", [1, 5], { context: 200_000, takes: ["text", "image"], can: ["tools", "reasoning", "json"], on: true }),
    model("google/gemini-sample", "Google", "Gemini Sample", [1.25, 10], { context: 1_048_576, takes: ["text", "image", "audio", "video", "file"], can: ["tools", "reasoning", "json"], rises: true }),
    model("meta/llama-sample-70b", "Meta", "Llama Sample 70B", [0.12, 0.3], { context: 131_072, on: true }),
    model("mistral/small-sample", "Mistral", "Small Sample", [0.05, 0.1], { can: ["tools", "json"], leaves: "2027-03-01" }),
    model("mistral/free-sample", "Mistral", "Free Sample", [0, 0], { context: 32_000, can: [] }),
    model("openai/embedding-small", "OpenAI", "Embedding Small", [0.02, 0], { kind: "embeddings", context: 8_192, can: [] }),
    model("sample/changing-price", "Sample", "Changing Price", null, { about: "Its price follows the time of day." }),
  ],
})

/** `console/llm-models` and `admin/ai/…`, as the platform admin who uses the sample. */
export function llmModels(store: SampleLlm, method: string, parts: string[], data: Record<string, unknown>): Answer {
  const at = `${method} ${parts.join("/")}`
  if (at === "GET console/llm-models") {
    return ok({
      manages: true, usable: store.source !== null, address: "https://panel.example/ai/v1", problem: "", source: store.source, models: store.source ? store.models : [],
    } satisfies LlmModels)
  }
  if (at === "POST console/llm-models/try") {
    const text = String(data.text ?? "")
    if (!text.trim() || text.length > 4000) return refuse(422, "Write something, up to 4,000 letters.")
    if (!store.models.some((m) => m.id === data.id && m.on)) return refuse(404, "There is no model like that, or it isn't switched on.")
    return ok({ text: `You asked: ${text.trim()}`, cost: 0.00042 })
  }
  if (at === "GET admin/ai/accounts") return ok(store.accounts)
  if (at === "PUT admin/ai/accounts") {
    const found = store.accounts.find((a) => a.account === data.account)
    if (!found) return refuse(404, "There is no account like that.")
    if (found.always && !data.on) return refuse(409, "The platform's own account always may.")
    found.on = data.on === true
    return ok(found)
  }
  if (at === "PUT admin/ai/source") {
    const key = String(data.key ?? "").trim()
    if (!key) return refuse(422, "Type the key.")
    if (/\s/.test(key)) return refuse(422, "This doesn't look like a key.")
    if (!key.startsWith("sk-")) return refuse(422, "This key isn't accepted.")
    store.source = { ends_in: key.slice(-4), from_server: false, readable: true }
    return ok(store.source)
  }
  if (at === "DELETE admin/ai/source") {
    if (!store.source) return refuse(409, "There is no key that was entered here.")
    store.source = null
    return { status: 204, body: null }
  }
  if (at === "PUT admin/ai/models") {
    if (data.on && !store.source) return refuse(409, "Add the key first.")
    const found = store.models.find((m) => m.id === data.id)
    if (!found) return refuse(404, "There is no model like that.")
    if (data.on && !found.fixed_price) return refuse(422, "This model has no fixed price, so a limit couldn't hold.")
    found.on = data.on === true
    return ok({ id: found.id, on: found.on })
  }
  return refuse(404, "Not found.")
}
