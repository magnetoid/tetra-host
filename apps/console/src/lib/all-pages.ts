import { api } from "./api-server"

const PAGE = 500

/** Everything from a list the backend answers in pages. */
export async function allPages<T>(path: string): Promise<T[]> {
  const all: T[] = []
  for (;;) {
    const page = await api<T[]>(`${path}?limit=${PAGE}&offset=${all.length}`)
    all.push(...page)
    if (page.length < PAGE) return all
  }
}
