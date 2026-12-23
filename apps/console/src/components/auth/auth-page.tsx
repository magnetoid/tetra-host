import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

/** What people see before they are signed in: one card in the middle of a quiet page. */
export function AuthPage({ title, waiting = false, children }: { title: string; waiting?: boolean; children: ReactNode }) {
  return (
    <main className="rows-arrive min-h-dvh bg-sidebar px-4 pt-[10vh] pb-18">
      <title>{`${title} | Tetra`}</title>
      {/* Draws itself once. While somebody waits, it keeps breathing. */}
      <svg
        viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" aria-hidden="true"
        className={cn("draw-mark mx-auto mb-6 size-10 text-primary", waiting && "animate-breathe")}
      >
        <path pathLength={1} d="M12 2.5 22 19 2 19ZM12 2.5 14.5 22 22 19M14.5 22 2 19" />
      </svg>
      <div className="mx-auto max-w-[400px] rounded-3xl border border-border bg-card p-6 text-card-foreground shadow-sm wide:p-8">
        <h1 className="mb-5 text-xl leading-tight font-semibold tracking-[-0.015em] wrap-anywhere">{title}</h1>
        {children}
      </div>
    </main>
  )
}
