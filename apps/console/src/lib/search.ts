/** What a page gets as `searchParams`. */
export type Search = Record<string, string | string[] | undefined>

/** The first value of each, for names that are given more than once. */
export function firstOfEach(search: Search): Record<string, string | undefined> {
  return Object.fromEntries(Object.entries(search).map(([name, value]) => [name, Array.isArray(value) ? value[0] : value]))
}
