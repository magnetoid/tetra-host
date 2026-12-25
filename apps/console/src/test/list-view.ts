/** What `next/headers` answers for somebody who chose the list on Overview. */
export const listView = {
  cookies: async () => ({ get: (name: string) => (name === "tetra-overview" ? { value: "list" } : undefined) }),
  headers: async () => new Headers(),
}
