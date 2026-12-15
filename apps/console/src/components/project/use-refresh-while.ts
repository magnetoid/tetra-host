"use client"

import { useRouter } from "next/navigation"
import { useEffect } from "react"

const LOOK_AGAIN = 3000

/** Read the page again every few seconds while something on it is still changing. */
export function useRefreshWhile(changing: boolean) {
  const router = useRouter()
  useEffect(() => {
    if (!changing) return
    const timer = setInterval(() => router.refresh(), LOOK_AGAIN)
    return () => clearInterval(timer)
  }, [changing, router])
}

/** The same, for a page that is made on the server. Show it only while something is changing. */
export function KeepRefreshing() {
  useRefreshWhile(true)
  return null
}
