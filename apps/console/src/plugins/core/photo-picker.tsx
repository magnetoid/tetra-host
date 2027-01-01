"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Avatar } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import type { Me } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"
import { smallPicture } from "@/lib/small-picture"

export function PhotoPicker({ name, photo }: { name: string; photo: string }) {
  const router = useRouter()
  const input = useRef<HTMLInputElement>(null)
  const [shown, setShown] = useState(photo)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function keep(next: string) {
    const me = await api<Me>("/account/photo", { method: "PUT", body: { photo: next } })
    setShown(me.photo)
    toast(next ? "Photo changed" : "Photo removed")
    // It is also in the corner of every page.
    router.refresh()
  }

  async function run(work: () => Promise<void>) {
    setBusy(true)
    setProblem(null)
    try {
      await work()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  async function choose(file: File) {
    let small: string
    try {
      small = await smallPicture(file)
    } catch {
      return setProblem("That file can't be read as a picture.")
    }
    await run(() => keep(small))
  }

  return (
    <div className="flex flex-wrap items-center gap-4">
      <Avatar name={name} photo={shown} className="size-16 text-xl" />
      <div className="grid gap-2">
        <div className="flex flex-wrap gap-2.5">
          <Button disabled={busy} onClick={() => input.current?.click()}>{shown ? "Change photo" : "Choose a photo"}</Button>
          {shown && <Button disabled={busy} onClick={() => run(() => keep(""))}>Remove photo</Button>}
        </div>
        <p className="text-[13px] text-muted-foreground">Your team sees it beside your name.</p>
        <Problem>{problem}</Problem>
      </div>
      <input
        ref={input}
        type="file"
        accept="image/*"
        aria-label="Choose a photo"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0]
          // So that the same file can be chosen again.
          event.target.value = ""
          if (file) void choose(file)
        }}
      />
    </div>
  )
}
