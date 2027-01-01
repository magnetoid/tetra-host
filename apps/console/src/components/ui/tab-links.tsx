import Link from "next/link"

/** shadcn/ui's tabs, as links: the open one is in the address, so it can be shared and the way back works. */
export function TabLinks({ label, tabs }: { label: string; tabs: { name: string; href: string; current: boolean }[] }) {
  return (
    <nav aria-label={label} className="flex max-w-full gap-0.5 overflow-x-auto rounded-lg bg-muted p-[3px]">
      {tabs.map((tab) => (
        <Link
          key={tab.name} href={tab.href} scroll={false} aria-current={tab.current ? "page" : undefined}
          className="rounded-md px-3 py-1 text-[13px] font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground aria-[current]:bg-background aria-[current]:text-foreground aria-[current]:shadow-sm"
        >
          {tab.name}
        </Link>
      ))}
    </nav>
  )
}
