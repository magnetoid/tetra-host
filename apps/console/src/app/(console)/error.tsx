"use client"

import { useEffect } from "react"

import { Page, PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"

export default function ConsoleError({ error, unstable_retry }: { error: Error; unstable_retry: () => void }) {
  useEffect(() => console.error(error), [error])
  return (
    <Page>
      <PageHeader title="This page couldn't be loaded" />
      <p className="mb-4">The server didn&apos;t answer as expected. Nothing was changed.</p>
      <Button onClick={() => unstable_retry()}>Try again</Button>
    </Page>
  )
}
