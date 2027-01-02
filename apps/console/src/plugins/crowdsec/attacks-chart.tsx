"use client"

import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts"

import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { number } from "@/components/ui/totals"

import type { AttacksPoint } from "./attacks-chart-card"

const CONFIG: ChartConfig = { attacks: { label: "Attacks", color: "var(--chart-1)" } }

export default function AttacksChart({ points }: { points: AttacksPoint[] }) {
  return (
    <ChartContainer config={CONFIG} className="h-52">
      <BarChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap={2} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="name" tickLine={false} axisLine={false} tickMargin={8} minTickGap={36} />
        <YAxis width={40} tickLine={false} axisLine={false} allowDecimals={false} />
        <ChartTooltip
          isAnimationActive={false}
          content={({ active, payload }) => {
            const point = payload?.[0]?.payload as AttacksPoint | undefined
            return active && point ? (
              <ChartTooltipContent title="Attacks" rows={[{ name: point.name, value: number.format(point.attacks), color: "var(--color-attacks)" }]} />
            ) : null
          }}
        />
        <Bar dataKey="attacks" fill="var(--color-attacks)" radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
      </BarChart>
    </ChartContainer>
  )
}
