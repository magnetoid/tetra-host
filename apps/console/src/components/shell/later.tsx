import { Button } from "@/components/ui/button"
import { classicHref } from "@/lib/classic"

import { PageHeader } from "./page-header"

type LaterProps = {
  title: string
  text: string
  /** The screen of the classic dashboard where this can be done until then. */
  classic?: string
}

/** Stands in for a screen that a later stage builds. */
export function Later({ title, text, classic }: LaterProps) {
  const href = classic ? classicHref(classic) : null
  return (
    <section className="max-w-[560px] rounded-2xl border border-dashed border-muted-foreground/40 px-7 py-10">
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="mt-1.5 text-muted-foreground">{text}</p>
      {href ? (
        <Button asChild className="mt-5">
          <a href={href}>Open in the classic dashboard</a>
        </Button>
      ) : (
        <p className="mt-3">This screen isn't built yet.</p>
      )}
    </section>
  )
}

export function later(title: string, text: string, classic?: string) {
  return function LaterScreen() {
    return <Later title={title} text={text} classic={classic} />
  }
}

/** The same for a page in the main menu, which brings its own heading. */
export function laterPage(heading: string, title: string, text: string, classic?: string) {
  return function LaterPage() {
    return (
      <>
        <PageHeader title={heading} />
        <Later title={title} text={text} classic={classic} />
      </>
    )
  }
}
