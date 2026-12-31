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

export type AnalyticsDay = { date: string; requests: number; pageviews: number; visits: number }
export type AnalyticsCount = { label: string; count: number }

export type Analytics = {
  /** Why there is nothing to show. The numbers are then 0. */
  note: string
  period: AnalyticsPeriod
  app: string | null
  /** False until the router wrote down a first request for the app. */
  counted: boolean
  /** All that was served: pages, pictures and scripts, to people and robots. */
  requests: number
  robots: number
  /** Answered with 500 or above. */
  failed: number
  bytes: number
  visitors: number
  pageviews: number
  visits: number
  bounceRate: number
  averageSeconds: number
  days: AnalyticsDay[]
  topPages: AnalyticsCount[]
  topReferrers: AnalyticsCount[]
}

/** What `/console/projects/{slug}/analytics/cloudflare` answers. No `domains` and no `note`: none of its domains is there. */
export type AtCloudflare = { note: string; domains: CloudflareDomain[] }
export type CloudflareDomain = {
  domain: string
  /** The first day in it: Cloudflare counts whole days. */
  since: string
  requests: number
  /** Answered by Cloudflare itself, without the server. */
  cached: number
  bytes: number
  threats: number
  visitorsADay: number
  days: { date: string; requests: number; cached: number }[]
}

/** What `/console/analytics` answers: all the team's apps in production. */
export type AppVisitors = {
  name: string
  address: string
  requests: number
  visitors: number
  pageviews: number
  /** False until the first request to it is counted. */
  counted: boolean
}
/** The sums of its apps. `days` are the visits of each day, or hour, and `requestsBy` the requests. */
export type ProjectVisitors = { slug: string; name: string; requests: number; visitors: number; pageviews: number; days: number[]; requestsBy: number[]; apps: AppVisitors[] }
export type AllAnalytics = { period: AnalyticsPeriod; requests: number; visitors: number; pageviews: number; projects: ProjectVisitors[] }
