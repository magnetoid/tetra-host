"use client"

import { Panel, useReactFlow } from "@xyflow/react"
import { Maximize, Minus, Plus, Spline, WandSparkles } from "lucide-react"
import type { ReactNode } from "react"

import { Tooltip } from "@/components/ui/tooltip"
import { cn } from "@/lib/cn"
import { motionOff } from "@/lib/motion"

/** Everything in view, clear of what floats over the map, but never larger than life. */
export const FIT = { maxZoom: 1, padding: { x: "64px", top: "72px", bottom: "24px" } } as const

/** The buttons at the side of the map. `onTidy` is null for people who can't move cards. */
export function MapTools({ arrows, onArrows, onTidy }: { arrows: boolean; onArrows: () => void; onTidy: (() => void) | null }) {
  const { zoomIn, zoomOut, fitView } = useReactFlow()
  const duration = motionOff() ? 0 : 120
  return (
    <Panel position="bottom-left" className="grid overflow-hidden rounded-lg border border-border bg-background shadow-xs">
      <Tool label="Zoom in" onClick={() => void zoomIn({ duration })}><Plus /></Tool>
      <Tool label="Zoom out" onClick={() => void zoomOut({ duration })}><Minus /></Tool>
      <Tool label="Show everything" onClick={() => void fitView({ ...FIT, duration: motionOff() ? 0 : 200 })}><Maximize /></Tool>
      {onTidy && <Tool label="Tidy up" onClick={onTidy}><WandSparkles /></Tool>}
      <Tool label="Arrows" pressed={arrows} onClick={onArrows}><Spline /></Tool>
    </Panel>
  )
}

function Tool({ label, pressed, onClick, children }: { label: string; pressed?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <Tooltip label={label} side="right">
      <button
        type="button" aria-label={label} aria-pressed={pressed} onClick={onClick}
        className={cn(
          "grid size-9 cursor-pointer place-items-center text-muted-foreground -outline-offset-2 not-first:border-t not-first:border-border hover:bg-accent hover:text-foreground [&>svg]:size-4",
          pressed === false && "opacity-60",
        )}
      >
        {children}
      </button>
    </Tooltip>
  )
}
