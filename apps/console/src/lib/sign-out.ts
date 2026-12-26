import { leaveFor } from "./leave-for"

export async function signOut(onProblem: (reason: string) => void, to = "/auth/login"): Promise<void> {
  const answer = await fetch("/api/session", { method: "DELETE" }).catch(() => null)
  if (answer?.ok) leaveFor(to)
  else onProblem("You're still signed in. The server didn't answer.")
}
