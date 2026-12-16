"use client"

import { useEffect } from "react"

import { Button } from "@/components/ui/button"

import { Page, PageHeader } from "./page-header"

/** What an error.tsx shows. */
export function LoadError({ error, unstable_retry }: { error: Error; unstable_retry: () => void }) {
  useEffect(() => console.error(error), [error])
  return (
    <Page>
      <PageHeader title="This page couldn't be loaded" />
      <p className="mb-4">The server didn't answer as expected. Nothing was changed.</p>
      <Button onClick={() => unstable_retry()}>Try again</Button>
    </Page>
  )
}
