"use client"

import dynamic from "next/dynamic"
import type { ReactNode } from "react"

import { useRefresh } from "@/components/project/use-refresh-while"
import { Loading, Skeleton } from "@/components/ui/skeleton"

import type { MapProps } from "./map-canvas"

/** What draws the map is a big part of the panel, so only this page loads it, and only in the browser. */
const MapCanvas = dynamic(() => import("./map-canvas"), {
  ssr: false,
  loading: () => <div className="flex-1 p-5"><Loading><Skeleton className="w-1/4" /></Loading></div>,
})

const QUICK = 3000
const SLOW = 30_000

/** The project as a map, as wide as the window. */
export function ProjectMap({ head, note, ...map }: MapProps & { head: ReactNode; note: string }) {
  useRefresh(map.cards.some((c) => c.service?.deploying) ? QUICK : SLOW)
  return (
    <section
      aria-label="Map" data-wide
      className="flex h-[max(480px,calc(100dvh-224px))] flex-col overflow-hidden rounded-2xl border border-border"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border bg-background px-3 py-2">
        <div>{head}</div>
        {note && <p className="min-w-0 text-[13px] text-muted-foreground">{note}</p>}
      </div>
      <div className="relative flex min-h-0 flex-1">
        <MapCanvas {...map} />
      </div>
    </section>
  )
}
