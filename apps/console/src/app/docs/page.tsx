import Link from "next/link"

import { Page, PageHeader } from "@/components/shell/page-header"
import { DOCS } from "@/lib/docs"

export default function DocsPage() {
  return (
    <main>
      <Page>
        <PageHeader title="Docs" />
        <p className="mb-6 text-muted-foreground">For people who run Tetra Host on their own server, or change it.</p>
        <ul className="max-w-[720px] divide-y divide-border border-y border-border">
          {DOCS.map((d) => (
            <li key={d.slug} className="py-4">
              <Link href={`/docs/${d.slug}`} className="font-medium text-link hover:underline">{d.title}</Link>
              <p className="mt-0.5 text-muted-foreground">{d.summary}</p>
            </li>
          ))}
        </ul>
      </Page>
    </main>
  )
}
