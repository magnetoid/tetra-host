"use client"

import { useEffect } from "react"

import { useEvery } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"

import { Page, PageHeader } from "./page-header"

const TRY_AGAIN = 10_000

/** What an error.tsx shows. A page left open comes back by itself, for example after the panel was updated. */
export function LoadError({ error, unstable_retry }: { error: Error; unstable_retry: () => void }) {
  useEffect(() => console.error(error), [error])
  useEvery(TRY_AGAIN, unstable_retry)
  return (
    <Page>
      <PageHeader title="This page couldn't be loaded" />
      <p className="mb-4">The server didn't answer as expected. Nothing was changed. It tries again by itself.</p>
      <Button onClick={() => unstable_retry()}>Try again</Button>
    </Page>
  )
}
