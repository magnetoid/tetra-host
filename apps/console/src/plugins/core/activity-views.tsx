import Link from "next/link"

/** Chooses what Activity shows. Both are addresses, so they can be opened in a tab or sent to somebody. */
export function ActivityViews({ views }: { views: { label: string; href: string; current: boolean }[] }) {
  return (
    <nav aria-label="What to show" className="flex w-fit gap-0.5 rounded-lg bg-muted p-0.5">
      {views.map(({ label, href, current }) => (
        <Link
          key={label}
          href={href}
          aria-current={current ? "page" : undefined}
          className="rounded-md px-3 py-1.5 text-muted-foreground hover:text-foreground aria-[current]:bg-background aria-[current]:font-medium aria-[current]:text-foreground aria-[current]:shadow-sm"
        >
          {label}
        </Link>
      ))}
    </nav>
  )
}
