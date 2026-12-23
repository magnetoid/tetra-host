import Link from "next/link"

import { ShowCurrent } from "./show-current"

/** The tabs under the name of a project or a domain. */
export function Tabs({ label, tabs }: { label: string; tabs: { key: string; label: string; href: string; current: boolean }[] }) {
  return (
    <nav aria-label={label} className="flex gap-[22px] overflow-x-auto px-0.5 pt-0.5">
      {tabs.map((tab) => (
        <Link
          key={tab.key}
          href={tab.href}
          aria-current={tab.current ? "page" : undefined}
          className="border-b-2 border-transparent pt-2 pb-2.5 whitespace-nowrap text-muted-foreground -outline-offset-2 hover:text-foreground aria-[current]:border-primary aria-[current]:font-medium aria-[current]:text-foreground"
        >
          {tab.label}
        </Link>
      ))}
      <ShowCurrent current={tabs.find((tab) => tab.current)?.key ?? ""} />
    </nav>
  )
}
