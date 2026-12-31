import { expect, it } from "vitest"

import type { AllAnalytics, ProjectVisitors } from "@/contract/analytics"

import { projectNumbers } from "./project-numbers"

const app = (counted: boolean) => ({ name: "a", address: "", requests: 0, visitors: 0, pageviews: 0, counted })
const project = (slug: string, more: Partial<ProjectVisitors> = {}): ProjectVisitors => ({
  slug, name: slug, requests: 0, visitors: 0, pageviews: 0, days: [0, 0], requestsBy: [0, 0], apps: [app(true)], ...more,
})
const all = (...projects: ProjectVisitors[]): AllAnalytics => ({
  period: "7d", projects, pageviews: 0,
  requests: projects.reduce((sum, p) => sum + p.requests, 0), visitors: projects.reduce((sum, p) => sum + p.visitors, 0),
})

it("adds up the visits and requests of all projects", () => {
  const { totals } = projectNumbers.numbers(all(
    project("a", { visitors: 2000, requests: 9000, days: [1, 2], requestsBy: [4000, 5000] }),
    project("b", { visitors: 104, requests: 30, days: [10, 0], requestsBy: [10, 20] }),
  ), "30d")
  expect(totals).toEqual([
    { name: "Visitors", value: "2,104", line: [11, 2], label: "Visits per day, 30 days", href: "/analytics?period=30d" },
    { name: "Requests", value: "9,030", line: [4010, 5020], label: "Requests per day, 30 days", href: "/analytics?period=30d" },
  ])
})

it("says each project's visitors, also none", () => {
  const { rows } = projectNumbers.numbers(all(project("a", { visitors: 1, days: [0, 1] }), project("b")), "24h")
  expect(rows).toEqual({
    a: { value: "1", sort: 1, line: [0, 1], label: "Visits per hour, 24 hours", phone: "1 visitor" },
    b: { value: "0", sort: 0, line: [0, 0], label: "Visits per hour, 24 hours", phone: "0 visitors" },
  })
})

it("knows nothing of a project until one of its apps is counted", () => {
  const { totals, rows } = projectNumbers.numbers(all(project("a", { apps: [app(false)] })), "7d")
  expect(rows).toEqual({})
  expect(totals.map((t) => [t.value, t.line])).toEqual([[null, []], [null, []]])
  expect(Object.keys(projectNumbers.numbers(all(project("b", { apps: [app(false), app(true)] })), "7d").rows)).toEqual(["b"])
  expect(projectNumbers.numbers(all(), "7d").totals[0].value).toBeNull()
})
