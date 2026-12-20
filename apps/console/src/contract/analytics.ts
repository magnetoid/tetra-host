/** What `/console/projects/{slug}/analytics` answers. The same shape as `app/modules/analytics/api.py`. */
export type AnalyticsPeriod = "24h" | "7d" | "30d" | "90d"

export const PERIODS: { value: AnalyticsPeriod; label: string; points: number }[] = [
  { value: "24h", label: "24 hours", points: 24 },
  { value: "7d", label: "7 days", points: 7 },
  { value: "30d", label: "30 days", points: 30 },
  { value: "90d", label: "90 days", points: 90 },
]

export const periodOf = (raw: string | undefined | null): AnalyticsPeriod =>
  PERIODS.find((p) => p.value === raw)?.value ?? "7d"

export type AnalyticsDay = { date: string; pageviews: number; visits: number }
export type AnalyticsCount = { label: string; count: number }

export type Analytics = {
  /** Why there is nothing to show. The numbers are then 0. */
  note: string
  period: AnalyticsPeriod
  app: string | null
  visitors: number
  pageviews: number
  visits: number
  bounceRate: number
  averageSeconds: number
  days: AnalyticsDay[]
  topPages: AnalyticsCount[]
  topReferrers: AnalyticsCount[]
  /** The script that counts visits, for the site's pages. */
  snippet: string
}
