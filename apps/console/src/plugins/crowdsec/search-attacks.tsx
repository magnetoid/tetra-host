"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { attacksLink } from "./words"

/** `chosen`: what else the list is narrowed down to, which stays. */
export function SearchAttacks({ chosen, search }: { chosen: Record<string, string | undefined>; search: string }) {
  const router = useRouter()
  const [typed, setTyped] = useState(search)
  function submit(event: FormEvent) {
    event.preventDefault()
    router.push(attacksLink({ ...chosen, search: typed.trim() }))
  }
  return (
    <form role="search" onSubmit={submit} className="flex min-w-0 gap-2">
      <Input
        type="search" aria-label="An address or a domain" placeholder="Address or domain" value={typed} maxLength={255}
        onChange={(event) => setTyped(event.target.value)} className="w-52 min-w-0"
      />
      <Button type="submit">Search</Button>
    </form>
  )
}
