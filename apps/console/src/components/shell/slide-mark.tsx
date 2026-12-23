"use client"

import { useLayoutEffect, useRef } from "react"

import { cn } from "@/lib/cn"
import { play } from "@/lib/motion"

type Box = { x: number; y: number; w: number; h: number }

/** Where each menu's mark was last. A page's tabs are made again on every page, so this can't live in them. */
const last = new Map<string, Box>()

/**
 * In a menu: lets the mark of the open page slide over from the link that had it before.
 *
 * The links draw their own mark, also without scripts. This one only stands in for it while it moves; the menu has
 * `data-sliding` meanwhile, which hides the link's own (globals.css). The menu must be `relative`.
 */
export function SlideMark({ name, current, shape }: { name: string; current: string; shape: "bar" | "fill" }) {
  const mark = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const element = mark.current
    const menu = element?.parentElement
    const link = menu?.querySelector<HTMLElement>(":scope > [aria-current]")
    if (!element || !menu || !link) return
    const to = { x: link.offsetLeft, y: link.offsetTop, w: link.offsetWidth, h: link.offsetHeight }
    const from = last.get(name)
    last.set(name, to)
    if (!from || !to.w || !to.h || (from.x === to.x && from.y === to.y && from.w === to.w)) return
    Object.assign(element.style, { left: `${to.x}px`, top: `${to.y}px`, width: `${to.w}px`, height: `${to.h}px` })
    const moving = play(
      element,
      [
        { transform: `translate(${from.x - to.x}px, ${from.y - to.y}px) scale(${from.w / to.w}, ${from.h / to.h})` },
        { transform: "none" },
      ],
      260,
    )
    if (!moving) return
    element.hidden = false
    menu.dataset.sliding = ""
    const done = () => {
      element.hidden = true
      delete menu.dataset.sliding
    }
    moving.finished.then(done, done)
    return () => moving.cancel()
  }, [name, current])
  // Once the menu is gone for good, its mark has nowhere to come from. A menu that is only made again, on the next
  // page of the same kind, has stored its own place by the time this looks.
  useLayoutEffect(() => () => {
    const left = last.get(name)
    setTimeout(() => { if (last.get(name) === left) last.delete(name) })
  }, [name])
  return (
    <span
      ref={mark}
      hidden
      aria-hidden="true"
      className={cn(
        "pointer-events-none absolute origin-top-left",
        shape === "bar" ? "border-b-2 border-primary" : "-z-10 rounded-md bg-selected",
      )}
    />
  )
}
