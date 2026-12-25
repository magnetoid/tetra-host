"use client"

import { BaseEdge, EdgeLabelRenderer, getBezierPath, Position, useInternalNode, type Edge, type EdgeProps, type InternalNode } from "@xyflow/react"
import { useState } from "react"

export type ArrowEdge = Edge<{ variables: string[]; pointed: boolean }, "arrow">

const middle = ({ internals: { positionAbsolute: at }, measured: { width = 0, height = 0 } }: InternalNode, side: Position) => ({
  x: at.x + (side === Position.Right ? width : side === Position.Left ? 0 : width / 2),
  y: at.y + (side === Position.Bottom ? height : side === Position.Top ? 0 : height / 2),
})

/** A dashed line between the two sides that face each other. Its variables show while it or its card is pointed at. */
export function Arrow({ source, target, data, markerEnd }: EdgeProps<ArrowEdge>) {
  const [from, to] = [useInternalNode(source), useInternalNode(target)]
  const [over, setOver] = useState(false)
  if (!from || !to) return null
  const [a, b] = [from.internals.positionAbsolute, to.internals.positionAbsolute]
  const wide = from.measured.width ?? 0
  const [out, into] = b.x >= a.x + wide ? [Position.Right, Position.Left]
    : a.x >= b.x + wide ? [Position.Left, Position.Right]
    : b.y > a.y ? [Position.Bottom, Position.Top] : [Position.Top, Position.Bottom]
  const [start, end] = [middle(from, out), middle(to, into)]
  const [path, x, y] = getBezierPath({
    sourceX: start.x, sourceY: start.y, sourcePosition: out, targetX: end.x, targetY: end.y, targetPosition: into,
  })
  const shown = over || data?.pointed
  return (
    <g onMouseEnter={() => setOver(true)} onMouseLeave={() => setOver(false)}>
      <BaseEdge
        path={path} markerEnd={markerEnd} interactionWidth={24}
        style={{ strokeDasharray: "5 5", stroke: shown ? "var(--primary)" : "var(--past)", strokeWidth: 1.5 }}
      />
      {shown && (
        <EdgeLabelRenderer>
          <div
            className="pointer-events-none absolute z-10 rounded-md border border-border bg-popover px-2 py-1 font-mono text-xs text-popover-foreground shadow-sm"
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
          >
            {data?.variables.map((name) => <div key={name}>{name}</div>)}
          </div>
        </EdgeLabelRenderer>
      )}
    </g>
  )
}
