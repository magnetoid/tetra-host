import { handle } from "@/sample/backend"
import { addHardCase } from "@/sample/hard-case"
import { createStore, type Store } from "@/sample/store"

import { ApiError, NotConnectedError } from "./errors"

export type ApiInit = { method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown }

// On globalThis so that it survives reloads of changed code.
const holder = globalThis as typeof globalThis & { __tetraSample?: Store }

export function resetSampleStore({ hardCase = false } = {}): void {
  const now = new Date()
  holder.__tetraSample = createStore(now)
  if (hardCase) addHardCase(holder.__tetraSample, now)
}

/** Call the backend from the server. Stage 2 adds the real one behind this same function. */
export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  if (process.env.TETRA_SAMPLE_DATA !== "1") throw new NotConnectedError()
  if (!holder.__tetraSample) resetSampleStore()
  const answer = handle(holder.__tetraSample!, init.method ?? "GET", path, init.body, new Date())
  if (answer.status >= 400) throw new ApiError(answer.status, answer.body)
  // A copy, as it would be over the network.
  return (answer.body === null ? undefined : structuredClone(answer.body)) as T
}
