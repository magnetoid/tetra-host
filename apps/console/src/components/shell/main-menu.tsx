import Link from "next/link"

import { segmentOf, type Item } from "@/contract/plugins"

export function MainMenu({ items, pathname }: { items: Item[]; pathname: string }) {
  const current = pathname.split("/")[1]
  return (
    <nav aria-label="Main" className="flex overflow-x-auto p-0.5 wide:flex-col wide:gap-0.5">
      {items.map((item) => (
        <Link
          key={item.id}
          href={`/${segmentOf(item)}`}
          aria-current={segmentOf(item) === current ? "page" : undefined}
          className="rounded-md px-2 py-[7px] wide:px-2.5 whitespace-nowrap hover:bg-accent aria-[current]:bg-selected aria-[current]:font-medium"
        >
          {item.label}
        </Link>
      ))}
    </nav>
  )
}
