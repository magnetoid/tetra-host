/** What the Errors plugin answers. The same shapes as `app/modules/errors/api.py`. */
export type ErrorIssue = { id: string; title: string; culprit: string; count: number; lastSeen: string }

export type ErrorsCard = {
  /** Crashes seen since the live version went live. */
  count: number
  /** Why there is nothing to show, such as no app yet. */
  note: string
  app: string | null
  /** Where the app's Sentry SDK sends crashes. */
  dsn: string
  /** The newest few. */
  issues: ErrorIssue[]
}

export type ErrorExplanation = {
  title: string
  culprit: string
  summary: string
  likelyCauses: string[]
  suggestedFixes: string[]
  confidence: "low" | "medium" | "high"
  source: "heuristic" | "ai"
}
