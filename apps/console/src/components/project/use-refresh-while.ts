"use client"

import { useRouter } from "next/navigation"
import { useEffect } from "react"

const LOOK_AGAIN = 3000

/** Read the page again every so many milliseconds, or never for null. Waits while nobody can see the window. */
export function useRefresh(every: number | null) {
  const router = useRouter()
  useEffect(() => {
    if (every === null) return
    let timer: ReturnType<typeof setInterval> | undefined
    const begin = () => {
      timer = setInterval(() => router.refresh(), every)
    }
    const change = () => {
      clearInterval(timer)
      if (document.hidden) return
      router.refresh()
      begin()
    }
    if (!document.hidden) begin()
    document.addEventListener("visibilitychange", change)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", change)
    }
  }, [every, router])
}

/** Read the page again every few seconds while something on it is still changing. */
export const useRefreshWhile = (changing: boolean) => useRefresh(changing ? LOOK_AGAIN : null)

/** The same, for a page that is made on the server. Show it only while something is changing. */
export function KeepRefreshing() {
  useRefreshWhile(true)
  return null
}
