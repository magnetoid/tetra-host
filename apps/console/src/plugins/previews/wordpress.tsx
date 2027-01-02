"use client"

import { Folder, FileText } from "lucide-react"
import { useRef, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { SwitchField } from "@/components/ui/switch"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const UPDATES = [
  { name: "WordPress", from: "6.8.1", to: "6.8.3", safety: true },
  { name: "WooCommerce", from: "9.8", to: "10.1", safety: false },
  { name: "Contact form", from: "5.9.8", to: "6.0", safety: true },
]
type Entry = { name: string; about: string; inside?: Entry[] }
const FILES: Entry[] = [
  { name: "wp-content", about: "Changed yesterday", inside: [
    { name: "plugins", about: "Changed yesterday", inside: [] },
    { name: "themes", about: "Changed 3 weeks ago", inside: [] },
    { name: "uploads", about: "Changed 2 hours ago", inside: [{ name: "menu-spring.jpg", about: "412 KB" }, { name: "opening-hours.pdf", about: "88 KB" }] },
  ] },
  { name: "wp-config.php", about: "3 KB, changed in October" },
  { name: ".htaccess", about: "1 KB, changed in October" },
]

export function WordPressScreen() {
  const [chosen, setChosen] = useState(UPDATES.map(({ name }) => name))
  const [auto, setAuto] = useState(true)
  const [sftp, setSftp] = useState(false)
  const [path, setPath] = useState<string[]>([])
  const files = useRef<HTMLHeadingElement>(null)
  function go(to: string[]) {
    setPath(to)
    files.current?.focus()
  }
  const entries = path.reduce<Entry[]>((at, name) => at.find((e) => e.name === name)?.inside ?? [], FILES)
  return (
    <Preview title="WordPress" text="Keep a WordPress site up to date, try changes on a copy, and get to its files.">
      <Part title="Updates" text="A backup is made first. If the site doesn't answer afterwards, it goes back by itself.">
        <Lines label="Updates">
          {UPDATES.map(({ name, from, to, safety }) => (
            <li key={name} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3 first:pt-0">
              <Checkbox
                label={name} about={`${from} to ${to}`} checked={chosen.includes(name)}
                onChange={({ target }) => setChosen(target.checked ? [...chosen, name] : chosen.filter((c) => c !== name))}
              />
              {safety && <Badge tone="warn">Closes a hole</Badge>}
            </li>
          ))}
        </Lines>
        <Button variant="primary" className="mt-4 mb-6" disabled={chosen.length === 0} onClick={() => pretend("nothing was updated.")}>
          {chosen.length === 1 ? "Update 1" : `Update ${chosen.length}`}
        </Button>
        <SwitchField label="Install security updates by itself" about="At night, one site at a time." checked={auto} onCheckedChange={setAuto} />
      </Part>
      <Part title="A copy to try things on" text="With its own address and database, hidden from search engines.">
        <Lines label="Copies">
          <Line title="staging.harborcafe.example" about="Made 6 days ago from the live site">
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => pretend("the copy stays as it was.")}>Copy again</Button>
              <Button onClick={() => pretend("the live site stays as it was.")}>Make it live</Button>
            </div>
          </Line>
        </Lines>
      </Part>
      <Part title="Files" heading={files} action={<Button onClick={() => pretend("no file was uploaded.")}>Upload</Button>}>
        <nav aria-label="Folder" className="mb-3 flex flex-wrap items-center gap-1.5">
          {["Site", ...path].map((name, i) => (
            <span key={`${i} ${name}`} className="flex items-center gap-1.5">
              {i > 0 && <span aria-hidden="true" className="text-muted-foreground">/</span>}
              {i === path.length ? <span aria-current="page" className="font-medium">{name}</span> : <Button variant="link" onClick={() => go(path.slice(0, i))}>{name}</Button>}
            </span>
          ))}
        </nav>
        {entries.length === 0 ? <p className="text-muted-foreground">This example folder is empty.</p> : (
          <Lines label="Files">
            {entries.map((entry) => {
              const Icon = entry.inside ? Folder : FileText
              return (
                <li key={entry.name} className="flex items-center gap-3 py-2.5">
                  <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    {entry.inside ? <Button variant="link" onClick={() => go([...path, entry.name])}>{entry.name}</Button> : <p className="wrap-anywhere">{entry.name}</p>}
                  </div>
                  <span className="text-[13px] text-muted-foreground">{entry.about}</span>
                </li>
              )
            })}
          </Lines>
        )}
      </Part>
      <Part title="SFTP">
        <SwitchField label="Let people in with SFTP" about="With an SSH key, not a password. They see only this site's files." checked={sftp} onCheckedChange={setSftp} />
        {sftp && (
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
            <p className="min-w-0 font-mono text-[13px] wrap-anywhere">sftp harbor-cafe@files.example</p>
            <Button aria-label="Copy the SFTP address" onClick={() => pretend("this address doesn't exist.")}>Copy</Button>
          </div>
        )}
      </Part>
    </Preview>
  )
}
