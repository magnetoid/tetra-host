import Link from "next/link"

import { LinkLabel } from "./link-label"
import { ShowCurrent } from "./show-current"
import { SlideMark } from "./slide-mark"

/** The tabs under the name of a project or a domain. */
export function Tabs({ label, tabs }: { label: string; tabs: { key: string; label: string; href: string; current: boolean }[] }) {
  return (
    <nav aria-label={label} className="relative flex gap-[22px] overflow-x-auto px-0.5 pt-0.5">
      {tabs.map((tab) => (
        <Link
          key={tab.key}
          href={tab.href}
          aria-current={tab.current ? "page" : undefined}
          className="border-b-2 border-transparent pt-2 pb-2.5 whitespace-nowrap text-muted-foreground -outline-offset-2 hover:text-foreground aria-[current]:border-primary aria-[current]:font-medium aria-[current]:text-foreground"
        >
          <LinkLabel>{tab.label}</LinkLabel>
        </Link>
      ))}
      <ShowCurrent current={tabs.find((tab) => tab.current)?.key ?? ""} />
      <SlideMark name={label} current={tabs.find((tab) => tab.current)?.key ?? ""} shape="bar" />
    </nav>
  )
}
