"use client"

import { useLayoutEffect, useRef, useSyncExternalStore } from "react"

import { countTo, motionOff } from "@/lib/motion"

const MS = 600
const never = () => () => {}

/** A figure that counts up to its value once, when you arrive on the page. `text` is the figure as it is written. */
export function CountUp({ text }: { text: string }) {
  const here = useRef<HTMLSpanElement>(null)
  // A page that came from the server has shown the figure already, and must not drop back to zero.
  const fromServer = useSyncExternalStore(never, () => false, () => true)
  const skip = useRef(fromServer)
  useLayoutEffect(() => {
    const element = here.current
    if (!element || skip.current || motionOff() || countTo(text, 0) === text) return
    let frame = 0
    const start = performance.now()
    const step = (now: number) => {
      const share = Math.min(1, (now - start) / MS)
      // Fast at first, slow at the end.
      element.textContent = countTo(text, 1 - (1 - share) ** 3)
      if (share < 1) frame = requestAnimationFrame(step)
    }
    step(start)
    return () => {
      cancelAnimationFrame(frame)
      element.textContent = text
    }
  }, [text])
  return <span ref={here}>{text}</span>
}
