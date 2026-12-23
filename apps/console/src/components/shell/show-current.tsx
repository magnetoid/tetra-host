"use client"

import { useEffect, useRef } from "react"

/** In a menu that may scroll sideways: brings the link of the open page into view. */
export function ShowCurrent({ current }: { current: string }) {
  const here = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const menu = here.current?.parentElement
    const link = menu?.querySelector("[aria-current]")
    if (!menu || !link) return
    const [around, inside] = [menu.getBoundingClientRect(), link.getBoundingClientRect()]
    // Not scrollIntoView, which may also move the page.
    menu.scrollLeft += inside.left + inside.width / 2 - (around.left + around.width / 2)
  }, [current])
  return <span ref={here} hidden />
}
