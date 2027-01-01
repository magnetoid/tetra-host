"use client"

/* shadcn/ui's chart, kept to what is used here. The colours are the console's own, which change with the theme. */

import type { ComponentProps, CSSProperties, ReactElement } from "react"
import { ResponsiveContainer, Tooltip } from "recharts"

import { cn } from "@/lib/cn"

/** What each line or bar is called, and its colour: `var(--chart-1)`. A mark uses it as `var(--color-NAME)`. */
export type ChartConfig = Record<string, { label: string; color: string }>

export function ChartContainer({ config, className, children, ...props }: Omit<ComponentProps<"div">, "children"> & {
  config: ChartConfig; children: ReactElement
}) {
  const colors = Object.fromEntries(Object.entries(config).map(([key, { color }]) => [`--color-${key}`, color])) as CSSProperties
  return (
    <div
      data-slot="chart"
      style={colors}
      className={cn(
        "w-full min-w-0 text-[12px]",
        "[&_.recharts-cartesian-axis-tick_text]:fill-chart-axis [&_.recharts-cartesian-grid_line]:stroke-chart-grid",
        "[&_.recharts-tooltip-cursor]:stroke-chart-cursor [&_.recharts-surface]:outline-hidden [&_.recharts-layer]:outline-hidden",
        className,
      )}
      {...props}
    >
      <ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer>
    </div>
  )
}

export const ChartTooltip = Tooltip

/** The small window beside the pointer. Each row is a name with its mark, and a number. */
export function ChartTooltipContent({ title, rows }: {
  title: string; rows: { name: string; value: string; color: string; dashed?: boolean }[]
}) {
  return (
    <div className="grid min-w-36 gap-1.5 rounded-lg border border-chart-tooltip-border bg-chart-tooltip-bg px-3 py-2 text-[13px] text-foreground shadow-md">
      <div className="font-medium">{title}</div>
      {rows.map((row) => (
        <div key={row.name} className="flex items-center gap-2">
          <span aria-hidden="true" className={cn("w-3 border-t-2", row.dashed && "border-dashed")} style={{ borderColor: row.color }} />
          <span className="text-muted-foreground">{row.name}</span>
          <span className="ml-auto pl-4 font-medium tabular-nums">{row.value}</span>
        </div>
      ))}
    </div>
  )
}
