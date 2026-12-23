import Link from "next/link"
import type { ReactNode } from "react"

import { segmentOf, type Item } from "@/contract/plugins"

import { Arrive } from "./arrive"
import { LinkLabel } from "./link-label"
import { ShowCurrent } from "./show-current"
import { SlideMark } from "./slide-mark"

/** A list of sections beside the chosen one. */
export function Sections({
  label,
  items,
  current,
  hrefFor,
  children,
}: {
  label: string
  items: Item[]
  current: string
  hrefFor: (segment: string) => string
  children: ReactNode
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-7 wide:grid-cols-[190px_minmax(0,1fr)] wide:gap-10">
      <nav aria-label={label} className="relative isolate flex gap-0.5 overflow-x-auto p-0.5 wide:flex-col">
        {items.map((item) => (
          <Link
            key={item.id}
            href={hrefFor(segmentOf(item))}
            aria-current={segmentOf(item) === current ? "page" : undefined}
            className="rounded-md px-2.5 py-[7px] whitespace-nowrap hover:bg-accent aria-[current]:bg-selected aria-[current]:font-medium"
          >
            <LinkLabel>{item.label}</LinkLabel>
          </Link>
        ))}
        <ShowCurrent current={current} />
        <SlideMark name={label} current={current} shape="fill" />
      </nav>
      <div className="min-w-0"><Arrive>{children}</Arrive></div>
    </div>
  )
}
