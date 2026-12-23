import type { ReactNode } from "react"

import { segmentOf, type Item } from "@/contract/plugins"

import { MenuLink } from "./menu-link"
import { SlideMark } from "./slide-mark"

export function MainMenu({ items, pathname, icons = {}, narrow = false }: {
  items: Item[]; pathname: string; icons?: Record<string, ReactNode>; narrow?: boolean
}) {
  const current = pathname.split("/")[1]
  return (
    <nav aria-label="Main" className="relative isolate flex overflow-x-auto p-0.5 wide:flex-col wide:gap-0.5">
      {items.map((item) => (
        <MenuLink
          key={item.id} href={`/${segmentOf(item)}`} label={item.label} icon={icons[item.id]}
          current={segmentOf(item) === current} narrow={narrow}
        />
      ))}
      {/* Named after the width too, so that it never slides from where a link was at the other width. */}
      <SlideMark name={narrow ? "Main, narrow" : "Main"} current={current} shape="fill" />
    </nav>
  )
}
