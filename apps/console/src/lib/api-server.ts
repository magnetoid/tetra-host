import { headers } from "next/headers"
import { redirect } from "next/navigation"

import { handle } from "@/sample/backend"
import { addHardCase } from "@/sample/hard-case"
import { signInLimited } from "@/sample/reach"
import { createStore, type Store } from "@/sample/store"

import { callBackend, callBackendText } from "./backend"
import { ApiError } from "./errors"
import { PATH_HEADER } from "./path-header"
import { signInAddress } from "./safe-next"
import { readToken } from "./session"

export type ApiInit = { method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown }

// On globalThis so that it survives reloads of changed code.
const holder = globalThis as typeof globalThis & { __tetraSample?: Store }

export function usesSampleData(): boolean {
  return process.env.TETRA_SAMPLE_DATA === "1"
}

export function resetSampleStore({ hardCase = false, limited = false } = {}): void {
  const now = new Date()
  holder.__tetraSample = createStore(now)
  if (hardCase) addHardCase(holder.__tetraSample, now)
  if (limited) signInLimited(holder.__tetraSample)
}

function fromSample(path: string, init: ApiInit) {
  if (!holder.__tetraSample) resetSampleStore()
  const answer = handle(holder.__tetraSample!, init.method ?? "GET", path, init.body, new Date())
  // A copy, as it would be over the network.
  return { status: answer.status, body: structuredClone(answer.body) }
}

const whereFrom = async () => (await headers()).get("X-Forwarded-For")

async function fromBackend(path: string, init: ApiInit) {
  const token = await readToken()
  return token ? callBackend(path, init, token, await whereFrom()) : { status: 401, body: { detail: "Sign in to continue." } }
}

/** Call the backend as the person signed in. For route handlers: every refusal is an ApiError. */
export async function send<T>(path: string, init: ApiInit = {}): Promise<T> {
  const { status, body } = await (usesSampleData() ? fromSample : fromBackend)(path, init)
  if (status >= 400) throw new ApiError(status, body)
  return (body === null ? undefined : body) as T
}

/** For what needs no session, such as an invitation. Answers refusals instead of throwing them. */
export async function askWithoutSession(
  path: string, init: ApiInit = {}, forwardedFor?: string | null,
): Promise<{ status: number; body: unknown }> {
  return usesSampleData() ? fromSample(path, init) : callBackend(path, init, undefined, forwardedFor)
}

/** Reads a CSV file as the person signed in. For route handlers, like `send`. */
export async function sendText(path: string): Promise<string> {
  const token = usesSampleData() ? "" : await readToken()
  if (token === undefined) throw new ApiError(401, { detail: "Sign in to continue." })
  const { status, body } = usesSampleData() ? fromSample(path, {}) : await callBackendText(path, token, await whereFrom())
  if (status >= 400) throw new ApiError(status, body)
  return body as string
}

/** `send` for screens, where a session that has ended leads to the sign-in and back. */
export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  try {
    return await send<T>(path, init)
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) throw error
  }
  redirect(signInAddress((await headers()).get(PATH_HEADER)))
}
