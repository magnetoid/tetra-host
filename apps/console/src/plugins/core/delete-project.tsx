"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { api, reasonOf } from "@/lib/api-client"
import { ApiError } from "@/lib/errors"
import { projectLink } from "@/lib/project-link"

/** Only an empty project can go: deleting a database would delete its backups too. */
export function DeleteProject({ slug, name, services }: { slug: string; name: string; services: string[] }) {
  const router = useRouter()
  const sending = useRef(false)
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState("")
  const [left, setLeft] = useState<string[]>([])

  function ask() {
    if (services.length > 0) return setLeft(services)
    setLeft([])
    setTyped("")
    setAsking(true)
  }

  async function remove() {
    if (typed !== name || sending.current) return
    sending.current = true
    try {
      await api(`/console/projects/${encodeURIComponent(slug)}`, { method: "DELETE" })
      toast(`${name} is deleted.`)
      // Still sending until the page is gone, or a second Enter would delete it again.
      return router.push("/projects")
    } catch (error) {
      setAsking(false)
      const still = error instanceof ApiError ? (error.body as { left?: string[] } | null)?.left : undefined
      if (still) setLeft(still)
      else toast.error(reasonOf(error))
    }
    sending.current = false
  }

  return (
    <section className="mt-8 max-w-[560px] border-t border-border pt-5">
      <h2 className="text-base font-semibold">Delete project</h2>
      <p className="mt-1 mb-3 text-muted-foreground">Works only when nothing is left in it. This can't be undone.</p>
      <Button variant="danger" onClick={ask}>Delete project</Button>
      {left.length > 0 && (
        <div role="alert" className="mt-3.5">
          <p>Remove everything in this project first.</p>
          <ul className="mt-1 flex flex-wrap gap-x-4">
            {left.map((service) => (
              <li key={service} className="min-w-0 wrap-anywhere">
                <Link href={projectLink(slug, "overview")} className="text-link hover:underline">{service}</Link>
              </li>
            ))}
          </ul>
        </div>
      )}
      <ConfirmDialog
        open={asking}
        title={`Delete ${name}?`}
        text="The project and its settings are removed. This can't be undone."
        confirm="Delete project"
        danger
        disabled={typed !== name}
        onConfirm={remove}
        onClose={() => setAsking(false)}
      >
        <Field label={<>Type {name} to confirm</>} className="mt-4 wrap-anywhere">
          <Input
            value={typed}
            autoComplete="off"
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()}
          />
        </Field>
      </ConfirmDialog>
    </section>
  )
}
