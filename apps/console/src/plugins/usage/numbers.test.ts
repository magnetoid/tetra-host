import { expect, it } from "vitest"

import type { Plan } from "@/contract/usage"

import { dollarsOf, fromPlan, toInput } from "./numbers"

const STARTER: Plan = {
  id: "p1", key: "starter", name: "Starter", description: "One small site", price_cents: 900, currency: "usd",
  max_apps: 3, max_domains: 5, max_mailboxes: 5, mail_storage_mb: 5120,
  cpu_millicores: 2500, mem_mb: 3072, disk_mb: 10240, is_archived: false, is_default: false, sort_order: 10,
}

it("turns what was typed into what the backend keeps", () => {
  expect(toInput({ ...fromPlan(STARTER), price: "9.99", vcpu: "0.5", name: " Small ", currency: " EUR " })).toMatchObject({
    price_cents: 999, cpu_millicores: 500, name: "Small", currency: "eur",
  })
  expect(toInput({ ...fromPlan(STARTER), price: "29", currency: "" })).toMatchObject({ price_cents: 2900, currency: "usd" })
})

it("changes nothing on a plan that is only opened and saved", () => {
  const { id: _id, is_archived: _archived, is_default: _default, ...kept } = STARTER
  expect(toInput(fromPlan(STARTER))).toEqual(kept)
})

it.each([
  [{ apps: "three" }, "Apps must be a number, 0 or more."],
  [{ apps: "" }, "Apps must be a number, 0 or more."],
  [{ domains: "-1" }, "Domains must be a number, 0 or more."],
  [{ price: "1e3" }, "Price must be a number, 0 or more."],
  [{ memoryMb: "1.5" }, "Memory (MB) must be a whole number."],
  [{ key: "Big Plan" }, "The key may hold small letters, digits and dashes."],
  [{ name: " " }, "Give the plan a name."],
])("refuses %o", (change, sentence) => {
  expect(toInput({ ...fromPlan(STARTER), ...change })).toBe(sentence)
})

it("takes dollars and cents above 0, and nothing else", () => {
  expect(["25", "12.34", " 0.5 "].map(dollarsOf)).toEqual([25, 12.34, 0.5])
  expect(["0", "0.00", "-5", "abc", "", "12.345", "1e3"].map(dollarsOf)).toEqual(Array(7).fill(null))
})
