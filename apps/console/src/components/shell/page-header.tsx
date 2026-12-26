import type { ReactNode } from "react"

import { cn } from "@/lib/cn"

import { Arrive } from "./arrive"

/**
 * The margins every page shares: it is as wide as the window, up to where lines get too long. In the console the row with
 * the account is above it already, so it starts higher there, unless it is `underTabs`.
 */
export function Page({ underTabs = false, children }: { underTabs?: boolean; children: ReactNode }) {
  return (
    <div className={cn("max-w-[1600px] has-data-wide:max-w-none px-4 pt-6 pb-18 wide:px-8 wide:pt-8 wide:pb-20", !underTabs && "wide:in-[#content]:pt-3")}>
      <Arrive>{children}</Arrive>
    </div>
  )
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
