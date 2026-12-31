import type { MarketplaceEntry } from "@/contract/templates"

/** Without capitals and accents, so that "Résumé" is found by "resume". */
const plain = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()

/** The apps of a category that hold every word, those with the words in their name first. */
export function search(apps: MarketplaceEntry[], words: string, category: string | null): MarketplaceEntry[] {
  const wanted = plain(words).split(/\s+/).filter(Boolean)
  const holds = (text: string) => wanted.every((word) => plain(text).includes(word))
  const found = apps.filter(
    (app) => (!category || app.category === category) && holds([app.name, app.description, app.category, ...app.tags].join(" ")),
  )
  if (!wanted.length) return found
  return [...found.filter((app) => holds(app.name)), ...found.filter((app) => !holds(app.name))]
}
