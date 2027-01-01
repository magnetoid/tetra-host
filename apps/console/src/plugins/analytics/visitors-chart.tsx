"use client"

import { Area, AreaChart, CartesianGrid, Line, XAxis, YAxis } from "recharts"

import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { number } from "@/components/ui/totals"

export type ChartPoint = { name: string; now: number; before: number | null; beforeName: string | null }

const short = new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 })

/** The period filled, and the one before as a dashed line. */
export default function VisitorsChart({ what, points }: { what: string; points: ChartPoint[] }) {
  const config: ChartConfig = {
    now: { label: what, color: "var(--chart-1)" }, before: { label: "Before", color: "var(--chart-axis)" },
  }
  return (
    <ChartContainer config={config} className="h-64">
      <AreaChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="name" tickLine={false} axisLine={false} tickMargin={8} minTickGap={36} />
        <YAxis width={40} tickLine={false} axisLine={false} allowDecimals={false} tickFormatter={short.format} />
        <ChartTooltip
          isAnimationActive={false}
          content={({ active, payload }) => {
            const point = payload?.[0]?.payload as ChartPoint | undefined
            if (!active || !point) return null
            return (
              <ChartTooltipContent title={what} rows={[
                { name: point.name, value: number.format(point.now), color: "var(--color-now)" },
                ...(point.before === null ? [] : [
                  { name: point.beforeName!, value: number.format(point.before), color: "var(--color-before)", dashed: true },
                ]),
              ]} />
            )
          }}
        />
        <Line dataKey="before" type="linear" stroke="var(--color-before)" strokeWidth={1.5} strokeDasharray="4 4" dot={false} activeDot={false} isAnimationActive={false} />
        <Area dataKey="now" type="linear" stroke="var(--color-now)" strokeWidth={2} fill="var(--color-now)" fillOpacity={0.12} isAnimationActive={false} />
      </AreaChart>
    </ChartContainer>
  )
}
