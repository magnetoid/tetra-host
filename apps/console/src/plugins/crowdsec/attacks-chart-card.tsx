"use client"

import dynamic from "next/dynamic"

import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { number } from "@/components/ui/totals"

// Only this page loads the library that draws it.
const Chart = dynamic(() => import("./attacks-chart"), { ssr: false, loading: () => <Skeleton className="h-52 w-full" /> })

export type AttacksPoint = { name: string; attacks: number }

export function AttacksChart({ points, each, periodName }: { points: AttacksPoint[]; each: "hour" | "day"; periodName: string }) {
  return (
    <Card aria-label={`Attacks per ${each}`}>
      <h3 className="mb-4 font-semibold">Attacks per {each}</h3>
      {points.every((p) => p.attacks === 0)
        ? <p className="grid h-52 place-items-center text-muted-foreground">No attacks in this time.</p>
        : <Chart points={points} />}
      <table className="sr-only">
        <caption>Attacks per {each}, {periodName}</caption>
        <thead><tr><th scope="col">{each === "hour" ? "Hour" : "Day"}</th><th scope="col">Attacks</th></tr></thead>
        <tbody>
          {points.map((p, i) => <tr key={i}><th scope="row">{p.name}</th><td>{number.format(p.attacks)}</td></tr>)}
        </tbody>
      </table>
    </Card>
  )
}
