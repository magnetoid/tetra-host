import { ApiError, UnreachableError } from "./errors"
import type { GitHubNews } from "./github-news"
import { safeNext, signInAddress } from "./safe-next"
import { goTo } from "./sso"

/** Back to a page of this panel with what happened. */
export function backWith(news: GitHubNews, page: string): Response {
  const to = new URL(safeNext(page), "http://here.invalid")
  to.searchParams.set("github", news)
  return goTo(to.pathname + to.search)
}

/** What became of a trip that the backend didn't accept. */
export function backAfter(error: unknown, page: string): Response {
  if (error instanceof UnreachableError) return backWith("away", page)
  if (!(error instanceof ApiError)) throw error
  if (error.status === 401) return goTo(signInAddress(page))
  const known: Record<number, GitHubNews> = { 400: "expired", 403: "not-allowed", 502: "away", 503: "away" }
  return backWith(known[error.status] ?? "failed", page)
}
