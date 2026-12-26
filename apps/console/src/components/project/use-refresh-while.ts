"use client"

import { useRouter } from "next/navigation"
import { useContext, useEffect, useEffectEvent } from "react"

import { BesideMap } from "./beside-map"

const LOOK_AGAIN = 3000
const NOW_AND_THEN = 30_000

/** Do something every so many milliseconds, or never for null. Waits while nobody can see the window. */
export function useEvery(every: number | null, act: () => void) {
  const now = useEffectEvent(act)
  useEffect(() => {
    if (every === null) return
    let timer: ReturnType<typeof setInterval> | undefined
    const begin = () => {
      timer = setInterval(() => now(), every)
    }
    const change = () => {
      clearInterval(timer)
      if (document.hidden) return
      now()
      begin()
    }
    if (!document.hidden) begin()
    document.addEventListener("visibilitychange", change)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", change)
    }
  }, [every])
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
