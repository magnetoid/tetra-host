"use client"

import { usePathname } from "next/navigation"
import { useLayoutEffect, useRef, type ReactNode } from "react"

import { play } from "@/lib/motion"

/** A page's content fades in and rises a little when you arrive: from CSS on the first page, from here after that. */
export function Arrive({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const box = useRef<HTMLDivElement>(null)
  const shown = useRef(pathname)
  useLayoutEffect(() => {
    if (shown.current === pathname) return
    shown.current = pathname
    // What changed is further in, such as a section beside its menu, and arrives by itself.
    if (box.current?.querySelector(".arrive")) return
    play(box.current, [{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], 280)
  }, [pathname])
  return <div ref={box} className="arrive">{children}</div>
}
