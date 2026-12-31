"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useEffect, useId, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { MarketplaceEntry } from "@/contract/templates"

import { marketplaceLink } from "./address"
import { AppLogo } from "./app-logo"
import { search } from "./search"

const AT_ONCE = 60

/** The apps to look through. What was looked for is in the address, so that Back opens the same list. */
export function AppShelf({ categories, apps }: { categories: string[]; apps: MarketplaceEntry[] }) {
  const params = useSearchParams()
  const [words, setWords] = useState(params.get("search") ?? "")
  const [category, setCategory] = useState(() => categories.find((c) => c === params.get("category")) ?? null)
  const [most, setMost] = useState(AT_ONCE)
  const address = params.toString()

  // The menu and Back change the address while this stays on the page. Letters typed since then are in it already,
  // which `params` may not know yet.
  useEffect(() => {
    const now = new URLSearchParams(window.location.search)
    const wanted = now.get("search") ?? ""
    setWords((typed) => (typed.trim() === wanted ? typed : wanted))
    setCategory(categories.find((c) => c === now.get("category")) ?? null)
  }, [address, categories])

  const from = { project: params.get("project"), env: params.get("env"), search: words.trim(), category }
  const looking = Boolean(from.search || category)
  const found = search(apps, words, category)

  function look(next: { words?: string; category?: string | null }) {
    const now = { words, category, ...next }
    setWords(now.words)
    setCategory(now.category)
    setMost(AT_ONCE)
    // Not through the router: it would read the page again at every letter.
    window.history.replaceState(null, "", marketplaceLink({ ...from, search: now.words.trim(), category: now.category }))
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <Input
        type="search" aria-label="Search apps" value={words} placeholder={`Search ${apps.length} apps`} className="max-w-[420px]"
        onChange={(event) => look({ words: event.target.value })}
      />
      <div className="flex flex-wrap gap-2" aria-label="Categories" role="group">
        {[null, ...categories].map((c) => (
          <Button key={c} variant={category === c ? "primary" : "secondary"} aria-pressed={category === c} onClick={() => look({ category: c })}>
            {c ?? "All"}
          </Button>
        ))}
      </div>
      {!looking && <Cards title="Popular" apps={apps.filter((app) => app.popular)} from={from} />}
      {found.length === 0
        ? <p className="text-muted-foreground">No app matches. Try other words or another category.</p>
        : <Cards title={looking ? "Apps found" : "All apps"} apps={found.slice(0, most)} from={from} />}
      {found.length > most && <div><Button onClick={() => setMost(most + AT_ONCE)}>Show more</Button></div>}
    </div>
  )
}

function Cards({ title, apps, from }: { title: string; apps: MarketplaceEntry[]; from: Parameters<typeof marketplaceLink>[0] }) {
  const id = useId()
  if (!apps.length) return null
  return (
    <section>
      <h2 id={id} className="mb-3 text-base font-semibold">{title}</h2>
      <ul aria-labelledby={id} className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,260px),1fr))] gap-3">
        {apps.map((app) => (
          <li
            key={app.id}
            className="relative flex items-start gap-3 rounded-xl border border-border p-3.5 has-[a:hover]:bg-muted has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-ring"
          >
            <AppLogo app={app} />
            <span className="min-w-0">
              {/* The whole card answers a click; its name is what is read out. */}
              <Link
                href={marketplaceLink(from, app.id)} prefetch={false} aria-describedby={`${id}-${app.id}`}
                className="block font-medium wrap-anywhere outline-none after:absolute after:inset-0 after:content-['']"
              >
                {app.name}
              </Link>
              <span id={`${id}-${app.id}`} className="line-clamp-2 text-[13px] text-muted-foreground">{app.description}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
