import type { ReactNode } from "react"

import { segmentOf, type Item } from "@/contract/plugins"

import { MenuLink } from "./menu-link"
import { ShowCurrent } from "./show-current"
import { SlideMark } from "./slide-mark"

/** The items of the menu on the left: the main ones or, with `under`, those of a part of the panel at that address. */
export function MainMenu({ items, pathname, label = "Main", under = "", icons = {}, narrow = false }: {
  items: Item[]; pathname: string; label?: string; under?: `/${string}` | ""; icons?: Record<string, ReactNode>; narrow?: boolean
}) {
  const current = pathname.slice(under.length).split("/")[1] ?? ""
  return (
    <nav aria-label={label} className="arrive relative isolate flex overflow-x-auto p-0.5 wide:flex-col wide:gap-0.5">
      {items.map((item) => (
        <MenuLink
          key={item.id} href={`${under}/${segmentOf(item)}`} label={item.label} icon={icons[item.id]}
          current={segmentOf(item) === current} narrow={narrow}
        />
      ))}
      <ShowCurrent current={current} />
      {/* Named after the width too, so that it never slides from where a link was at the other width. */}
      <SlideMark name={narrow ? `${label}, narrow` : label} current={current} shape="fill" />
    </nav>
  )
}
