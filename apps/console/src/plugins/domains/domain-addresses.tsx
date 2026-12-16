"use client"

import Link from "next/link"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import type { Address } from "@/contract/domains"

import { AddressList } from "./address-list"

/** The addresses under one domain, whichever app they open. */
export function DomainAddresses({
  initial,
  places,
  canChange,
}: {
  initial: Address[]
  places: Record<string, { text: string; href: string }>
  canChange: boolean
}) {
  const [addresses, setAddresses] = useState(initial)
  if (addresses.length === 0) {
    return (
      <div className="border-t border-border py-4">
        <p>No app opens at this domain yet.</p>
        {canChange && <Button asChild className="mt-3"><Link href="/new/domain">Add a domain</Link></Button>}
      </div>
    )
  }
  return <AddressList label="Addresses" addresses={addresses} places={places} canChange={canChange} onChange={setAddresses} />
}
