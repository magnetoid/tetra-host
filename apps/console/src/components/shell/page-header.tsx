import type { ReactNode } from "react"

import { Arrive } from "./arrive"

/** The width and margins every page shares. */
export function Page({ children }: { children: ReactNode }) {
  return <div className="mx-auto max-w-[1080px] px-4 pt-6 pb-18 wide:px-8 wide:pt-8 wide:pb-20"><Arrive>{children}</Arrive></div>
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-center gap-3">
      <title>{`${title} | Tetra`}</title>
      <h1 className="mr-auto max-w-full truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{title}</h1>
      {children}
    </header>
  )
}
