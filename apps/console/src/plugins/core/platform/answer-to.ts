import { unstable_rethrow } from "next/navigation"

import { api } from "@/lib/api-server"
import { isNotFound } from "@/lib/errors"

/** The answer, or null when it failed. The page still shows without it. */
export async function answerTo<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path)
  } catch (error) {
    // Leading to the sign-in is not a failure.
    unstable_rethrow(error)
    // Nor is a plugin that is switched off.
    if (!isNotFound(error)) console.error(error)
    return null
  }
}
