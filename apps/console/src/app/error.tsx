"use client"

import type { ComponentProps } from "react"

import { LoadError } from "@/components/shell/load-error"

/** Also covers what the console's own layout needs, such as who is signed in. */
export default function RootError(props: ComponentProps<typeof LoadError>) {
  return (
    <main>
      <LoadError {...props} />
    </main>
  )
}
