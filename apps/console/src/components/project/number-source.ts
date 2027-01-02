import type { AnalyticsPeriod } from "@/contract/analytics"

/** A number for all projects together, with its line. */
export type Total = {
  name: string
  /** Null: unknown. */
  value: string | null
  /** Of each hour or day, null where it isn't known. */
  line: (number | null)[]
  /** What the line counts, read aloud. */
  label: string
  /** The line's numbers are bytes. */
  bytes?: boolean
  href: string
}

/** A project's number. What isn't known has none. */
export type RowNumber = {
  value: string
  note?: string
  /** To sort by. */
  sort: number
  line?: number[]
  label?: string
  /** How a row says it on a phone, such as "820 MB of memory". */
  phone: string
}

/** `rows` by the project's slug. */
export type Numbers = { totals: Total[]; rows: Record<string, RowNumber> }

/** What a plugin counts for each project: a column of Projects, and the totals above the list. */
export type NumberSource<T> = {
  /** Not for every project: a line on the rows that have one, in place of a column and totals. */
  onlyLine?: boolean
  path(period: AnalyticsPeriod): string
  numbers(data: T, period: AnalyticsPeriod): Numbers
}

/** A column while it is on its way. It becomes null when it can't be read. */
export type NumberColumn = { segment: string; label: string; onlyLine?: boolean; numbers: Promise<Numbers | null> }

/** The same in the browser. Undefined: still on its way. */
export type ArrivedColumn = Omit<NumberColumn, "numbers"> & { numbers: Numbers | null | undefined }
