import Link from "next/link"
import { notFound } from "next/navigation"

import { Page, PageHeader } from "@/components/shell/page-header"
import { DOCS } from "@/lib/docs"

export const generateStaticParams = () => DOCS.map(({ slug }) => ({ slug }))

export default async function DocPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params
  const doc = DOCS.find((d) => d.slug === slug)
  if (!doc) notFound()
  return (
    <main>
      <Page>
        <p className="mb-3"><Link href="/docs" className="text-link hover:underline">All docs</Link></p>
        <PageHeader title={doc.title} />
        <div className="grid max-w-[720px] gap-7">
          <p className="text-muted-foreground">{doc.summary}</p>
          {doc.sections.map(({ heading, lines }) => (
            <section key={heading}>
              <h2 className="mb-2 text-base font-semibold">{heading}</h2>
              <ul className="grid list-disc gap-1.5 pl-5">
                {lines.map((line) => <li key={line}><Line text={line} /></li>)}
              </ul>
            </section>
          ))}
        </div>
      </Page>
    </main>
  )
}

/** Every second part of a line, between backticks, is code. */
function Line({ text }: { text: string }) {
  return text.split("`").map((part, i) => (i % 2 ? <code key={i} className="font-mono text-[12px] wrap-anywhere">{part}</code> : part))
}
