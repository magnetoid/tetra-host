import { expect, it } from "vitest"

import type { MarketplaceEntry } from "@/contract/templates"

import { search } from "./search"

const app = (name: string, description: string, tags: string[] = [], category = "Websites"): MarketplaceEntry => ({
  id: name.toLowerCase(), name, description, category, tags, logo: "", popular: false,
})
const apps = [
  app("Ghost", "A blog that competes with WordPress."), app("Résumé", "Makes your CV.", ["jobs"], "Business"),
  app("WordPress", "The best known way to make a site.", ["blog"]),
]
const names = (words: string, category: string | null = null) => search(apps, words, category).map((a) => a.name)

it("finds by name, tag, description and category, whatever the capitals, accents and order of words", () => {
  expect(names("resume")).toEqual(["Résumé"])
  expect(names("  press WORD ")).toEqual(["WordPress", "Ghost"])
  expect(names("jobs")).toEqual(["Résumé"])
  expect(names("blog")).toEqual(["Ghost", "WordPress"])
  expect(names("business")).toEqual(["Résumé"])
  expect(names("nothing like it")).toEqual([])
})

it("puts apps with the words in their name first", () => {
  expect(names("wordpress")).toEqual(["WordPress", "Ghost"])
})

it("stays inside a category", () => {
  expect(names("", "Business")).toEqual(["Résumé"])
  expect(names("blog", "Business")).toEqual([])
})
