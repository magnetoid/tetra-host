import type { ReactNode } from "react"

/** What people see before they are signed in. */
export function AuthPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto max-w-[360px] px-4 pt-[18vh] pb-18">
      <title>{`${title} | Tetra`}</title>
      <h1 className="mb-6 text-2xl leading-tight font-semibold tracking-[-0.015em] wrap-anywhere">{title}</h1>
      {children}
    </main>
  )
}
