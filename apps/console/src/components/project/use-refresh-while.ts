"use client"

import { useRouter } from "next/navigation"
import { useContext, useEffect, useEffectEvent, useTransition } from "react"

import { mayReadAgain } from "@/lib/may-read-again"

import { BesideMap } from "./beside-map"

const LOOK_AGAIN = 3000
const NOW_AND_THEN = 30_000

/**
 * Read something again every so many milliseconds, or never for null. Waits while nobody can see the window, while the
 * panel doesn't answer, and for the last reading to be done: a new one would throw away what that one brings.
 */
export function useEvery(every: number | null, read: () => void | Promise<void>) {
  const [reading, start] = useTransition()
  const now = useEffectEvent(() => start(read))
  useEffect(() => {
    if (every === null || reading) return
    let over = false
    let asking = false
    const look = async () => {
      if (asking) return
      asking = true
      const may = await mayReadAgain()
      asking = false
      if (may && !over && !document.hidden) now()
    }
    let timer: ReturnType<typeof setInterval> | undefined
    const begin = () => {
      timer = setInterval(look, every)
    }
    const change = () => {
      clearInterval(timer)
      if (document.hidden) return
      void look()
      begin()
    }
    if (!document.hidden) begin()
    document.addEventListener("visibilitychange", change)
    return () => {
      over = true
      clearInterval(timer)
      document.removeEventListener("visibilitychange", change)
    }
  }, [every, reading])
}

/** Read the page again every so many milliseconds, or never for null. */
export function useRefresh(every: number | null) {
  const router = useRouter()
  useEvery(every, () => router.refresh())
}

/** Read the page again every few seconds while something on it is still changing. */
export const useRefreshWhile = (changing: boolean) => useRefresh(changing ? LOOK_AGAIN : null)

/**
 * For a page whose content changes by itself: read again every half minute, and every few seconds while something on
 * it is `busy`. Beside the map only the latter, since the map reads all of the page now and then.
 */
export function useStaysCurrent(busy: boolean) {
  const besideMap = useContext(BesideMap)
  useRefresh(busy ? LOOK_AGAIN : besideMap ? null : NOW_AND_THEN)
}

/** The same, for a page that is made on the server. */
export function StaysCurrent({ busy = false }: { busy?: boolean }) {
  useStaysCurrent(busy)
  return null
}
