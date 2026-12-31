import { expect, it } from "vitest"

import type { MeasuredUse, ProjectUse } from "@/contract/usage"

import { projectNumbers } from "./project-numbers"

const MB = 1024 ** 2
const project = (slug: string, more: Partial<ProjectUse>): ProjectUse => ({
  slug, name: slug, memory: null, cpu: null, disk: null, traffic: null, services: [], ...more,
})
const use = (more: Partial<MeasuredUse> = {}): MeasuredUse => ({
  period: "7d", dates: [], memory: { average: 2048 * MB, most: null, by: [null, 2048 * MB] }, cpu: { average: null, by: [] },
  disk: { now: 512 * MB, missing: 0, by: [512 * MB] }, traffic: { total: null, by: [] }, ai: { total: null, by: [] },
  projects: [], removed: null, ...more,
})

it("says the memory and disk of all projects", () => {
  expect(projectNumbers.numbers(use(), "7d").totals).toEqual([
    { name: "Memory", value: "2.0 GB", line: [null, 2048 * MB], label: "Memory per day, 7 days", bytes: true, href: "/usage" },
    { name: "Disk", value: "512 MB", line: [512 * MB], label: "Disk per day, 7 days", bytes: true, href: "/usage" },
  ])
  const unknown = use({ memory: { average: null, most: null, by: [] }, disk: { now: null, missing: 1, by: [] } })
  expect(projectNumbers.numbers(unknown, "24h").totals.map((t) => [t.value, t.href])).toEqual([
    [null, "/usage?period=24h"], [null, "/usage?period=24h"],
  ])
})

it("says each project's memory and processor, and nothing of what wasn't measured", () => {
  const projects = [project("a", { memory: 820 * MB, cpu: 1200 }), project("b", { memory: 0 }), project("c", { cpu: 5 })]
  expect(projectNumbers.numbers(use({ projects }), "7d").rows).toEqual({
    a: { value: "820 MB", note: "1.2 CPU", sort: 820 * MB, phone: "820 MB of memory" },
    b: { value: "0 MB", sort: 0, phone: "0 MB of memory" },
  })
})
