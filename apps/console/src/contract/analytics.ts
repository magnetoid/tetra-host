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

/** Only Analytics itself knows a year: it is added up from finished days. */
export type ReportPeriod = AnalyticsPeriod | "12m"
export const REPORT_PERIODS: { value: ReportPeriod; label: string; points: number }[] = [
  ...PERIODS, { value: "12m", label: "12 months", points: 365 },
]
export const reportPeriodOf = (raw: string | undefined | null): ReportPeriod =>
  REPORT_PERIODS.find((p) => p.value === raw)?.value ?? "7d"

/** An hour or a day. `requests` is null in a report that is narrowed down. */
export type ReportPoint = { date: string; visits: number; pageviews: number; requests: number | null }

/** What a report can be narrowed down to. Empty is everything. */
export const NARROWS = ["page", "source", "country", "device"] as const
export type Narrow = (typeof NARROWS)[number]

/** What `/console/analytics/report` and `/console/projects/{slug}/analytics/report` answer. */
export type AnalyticsReport = {
  note: string
  period: ReportPeriod
  app: string | null
  counted: boolean
  /** People on the sites in the last five minutes. */
  online: number
  /** What is null isn't known of some visitors only. */
  totals: {
    visitors: number; pageviews: number; visits: number; bounceRate: number; averageSeconds: number
    requests: number | null; robots: number | null; failed: number | null; bytes: number | null
    /** Half of all answers took less than so many milliseconds, or "more" than 3000. */
    typical: "100" | "300" | "1000" | "3000" | "more" | null
  }
  /** In percent against the time as long before. Null when it can't be told. */
  change: Record<"visitors" | "pageviews" | "visits" | "requests" | "failed", number | null>
  days: ReportPoint[]
  daysBefore: ReportPoint[] | null
  pages: AnalyticsCount[]
  sources: AnalyticsCount[]
  /** Two letters each, "" for unknown. */
  countries: AnalyticsCount[]
  devices: AnalyticsCount[]
  robots: AnalyticsCount[]
  /** Such as "404 /old". */
  failedAddresses: AnalyticsCount[]
}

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
export type AllAnalytics = { period: ReportPeriod; requests: number; visitors: number; pageviews: number; projects: ProjectVisitors[] }
