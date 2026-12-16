"use client"

import { useId, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Select } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import type { ZoneSettings } from "@/contract/domains"
import { api, reasonOf } from "@/lib/api-client"

const ENCRYPTION: Record<string, string> = {
  off: "Off", flexible: "Only between visitors and Cloudflare", full: "All the way", strict: "All the way, certificate checked",
}
const PROTECTION: Record<string, string> = {
  off: "Off", essentially_off: "Almost off", low: "Low", medium: "Medium", high: "High", under_attack: "Under attack",
}
const DNSSEC: Record<string, string> = {
  active: "On", disabled: "Off", pending: "Waiting for the DS record where you bought the domain",
  "pending-disabled": "Being switched off", error: "On, with an error at Cloudflare",
}
const ON_OFF: Record<string, string> = { on: "On", off: "Off" }

/** How Cloudflare treats the visitors of a domain. `settings` is null when none of it could be read. */
export function ZoneTools({
  zone,
  domain,
  settings,
  canChange,
}: {
  zone: string
  domain: string
  settings: ZoneSettings | null
  canChange: boolean
}) {
  const base = `/dns/zones/${encodeURIComponent(zone)}`
  const sending = useRef(false)
  const [values, setValues] = useState<ZoneSettings>(
    settings ?? { ssl: "", always_use_https: "", development_mode: "", security_level: "", dnssec: "" },
  )
  const [busy, setBusy] = useState(false)
  const [emptying, setEmptying] = useState(false)

  async function send(method: "PATCH" | "POST", path: string, body: object, done: string, after?: Partial<ZoneSettings>) {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    try {
      await api(base + path, { method, body })
      if (after) setValues((now) => ({ ...now, ...after }))
      toast(done)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }
  const change = (setting: keyof ZoneSettings, value: string) =>
    send("PATCH", "/settings", { setting, value }, "Saved. It counts right away.", { [setting]: value })

  const shared = { canChange, busy }
  return (
    <section aria-labelledby="cloudflare" className="mt-10">
      <h2 id="cloudflare" className="text-base font-semibold">Cloudflare</h2>
      <p className="mt-1 mb-3 text-muted-foreground">Counts for addresses whose traffic goes through Cloudflare.</p>
      <div className="border-t border-border">
        <Setting {...shared} label="Encryption" help="Between visitors, Cloudflare and the server." value={values.ssl} words={ENCRYPTION} onChange={(v) => change("ssl", v)} />
        <Setting {...shared} toggle label="Always use HTTPS" help="Sends visitors of http:// on to https://." value={values.always_use_https} words={ON_OFF} onChange={(v) => change("always_use_https", v)} />
        <Setting {...shared} label="Protection" help="How readily Cloudflare questions a visitor before letting them in." value={values.security_level} words={PROTECTION} onChange={(v) => change("security_level", v)} />
        <Setting {...shared} toggle label="Development mode" help="For three hours, visitors always get the newest files." value={values.development_mode} words={ON_OFF} onChange={(v) => change("development_mode", v)} />
        <Setting
          {...shared} label="DNSSEC" toggle isOn={(v) => v === "active" || v === "pending"}
          help="Signs DNS answers. After switching it on, add the DS record from Cloudflare where you bought the domain."
          value={values.dnssec} words={DNSSEC}
          onChange={(v) => send(
            "PATCH", "/dnssec", { status: v === "on" ? "active" : "disabled" }, "Saved.", { dnssec: v === "on" ? "pending" : "disabled" },
          )}
        />
        {canChange && (
          <Row label="Stored copies" help="Cloudflare keeps copies of your files so that pages open faster.">
            <Button disabled={busy} onClick={() => setEmptying(true)}>Empty the cache</Button>
          </Row>
        )}
      </div>
      <ConfirmDialog
        open={emptying}
        title={`Empty the cache of ${domain}?`}
        text="Pages load a little slower until Cloudflare has copied the files again."
        confirm="Empty the cache"
        onConfirm={() => {
          setEmptying(false)
          void send("POST", "/purge", { everything: true }, "The cache is being emptied.")
        }}
        onClose={() => setEmptying(false)}
      />
    </section>
  )
}

function Setting({
  label, help, value, words, canChange, busy, toggle = false, isOn = (v) => v === "on", onChange,
}: {
  label: string
  help: string
  /** Empty when it couldn't be read. */
  value: string
  words: Record<string, string>
  canChange: boolean
  busy: boolean
  toggle?: boolean
  isOn?: (value: string) => boolean
  onChange: (value: string) => void
}) {
  const id = useId()
  const said = value ? (words[value] ?? value) : "Not known"
  if (!value || !canChange) return <Row label={label} help={help}><span>{said}</span></Row>
  return (
    <Row label={label} help={help} id={id}>
      {toggle ? (
        <>
          {words !== ON_OFF && <span className="text-[13px] text-muted-foreground">{said}</span>}
          <Switch
            aria-labelledby={id} aria-describedby={`${id}-help`} checked={isOn(value)} disabled={busy}
            onCheckedChange={(on) => onChange(on ? "on" : "off")}
          />
        </>
      ) : (
        <Select aria-labelledby={id} aria-describedby={`${id}-help`} value={value} disabled={busy} onChange={(event) => onChange(event.target.value)}>
          {/* One that this panel doesn't know yet stays chosen. */}
          {!(value in words) && <option value={value}>{value}</option>}
          {Object.entries(words).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
        </Select>
      )}
    </Row>
  )
}

function Row({ label, help, id, children }: { label: string; help: string; id?: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border py-3.5">
      <div className="min-w-0 flex-[1_1_260px]">
        <div id={id} className="font-medium">{label}</div>
        <div id={id && `${id}-help`} className="text-[13px] text-muted-foreground">{help}</div>
      </div>
      <div className="flex max-w-full min-w-0 items-center gap-2.5">{children}</div>
    </div>
  )
}
