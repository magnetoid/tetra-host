"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { ProjectAddresses } from "@/contract/domains"

import { AddAddress } from "./add-address"
import { AddressList } from "./address-list"

/** Every address that opens one app. */
export function AppAddresses({ project, env, initial }: { project: string; env: string; initial: ProjectAddresses }) {
  const { app, automatic, canAdd, note } = initial
  const [addresses, setAddresses] = useState(initial.addresses)
  const [adding, setAdding] = useState(false)
  return (
    <section aria-labelledby="own-domains" className="max-w-[820px]">
      <div className="mb-3.5 flex flex-wrap items-center gap-2">
        <h2 id="own-domains" className="mr-auto text-base font-semibold">Domains</h2>
        {canAdd && !adding && <Button variant="primary" onClick={() => setAdding(true)}>Add a domain</Button>}
      </div>
      {note && <p className="mb-4 text-muted-foreground">{note}</p>}
      {adding && (
        <div className="mb-5 max-w-[560px] rounded-lg border border-border p-4">
          <AddAddress
            project={project} env={env} app={app}
            onClose={() => setAdding(false)}
            onAdded={(address) => {
              setAddresses([address, ...addresses])
              setAdding(false)
              toast(`${address.hostname} is added. Now add its DNS records.`)
            }}
          />
        </div>
      )}
      {addresses.length > 0 ? (
        <AddressList label="Domains" addresses={addresses} canChange={canAdd} onChange={setAddresses} />
      ) : !note && !adding && <p className="border-t border-border py-4">No domain of your own yet.</p>}
      {automatic && (
        <p className="mt-5 text-muted-foreground">
          From the panel, it always has{" "}
          <a href={`https://${automatic}`} target="_blank" rel="noreferrer" className="text-link wrap-anywhere hover:underline">
            {automatic}<span className="sr-only"> (opens in a new tab)</span>
          </a>
        </p>
      )}
    </section>
  )
}
