import { PageHeader } from "./page-header"

/** Stands in for a screen that a later stage builds. */
export function Later({ title, text }: { title: string; text: string }) {
  return (
    <section className="max-w-[560px] rounded-2xl border border-dashed border-muted-foreground/40 px-7 py-10">
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="mt-1.5 text-muted-foreground">{text}</p>
      <p className="mt-3">This screen isn&apos;t built yet.</p>
    </section>
  )
}

export function later(title: string, text: string) {
  return function LaterScreen() {
    return <Later title={title} text={text} />
  }
}

/** The same for a page in the main menu, which brings its own heading. */
export function laterPage(heading: string, title: string, text: string) {
  return function LaterPage() {
    return (
      <>
        <PageHeader title={heading} />
        <Later title={title} text={text} />
      </>
    )
  }
}
