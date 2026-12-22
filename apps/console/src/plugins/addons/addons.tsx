"use client"

import { useId, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Select } from "@/components/ui/select"
import type { AddonService, AddonZone, AddonZones, ZonePlan } from "@/contract/addons"
import { api, reasonOf } from "@/lib/api-client"

import { planOf, priceOf } from "./words"

type Asking =
  | { kind: "plan"; zone: AddonZone; plan: ZonePlan }
  | { kind: "service"; zone: AddonZone; service: AddonService }

/** The team's zones: each one's plan and services, and changing them after saying what is billed. */
export function Addons({
  initial, catalog, canChange, canBuy,
}: { initial: AddonZones; catalog: AddonService[]; canChange: boolean; canBuy: boolean }) {
  const [zones, setZones] = useState(initial.zones)
  const [asking, setAsking] = useState<Asking | null>(null)
  const [busy, setBusy] = useState(false)
  // Plans come with the plan change; the rest is turned on one by one.
  const extras = catalog.filter((s) => s.activation !== "plan")
  const nameOf = (key: string) => catalog.find((s) => s.key === key)?.name ?? key

  const update = (id: string, change: Partial<AddonZone>) =>
    setZones((all) => all.map((z) => (z.id === id ? { ...z, ...change } : z)))

  async function confirm() {
    if (!asking || busy) return
    setBusy(true)
    const { zone } = asking
    const at = `/cloudflare/zones/${encodeURIComponent(zone.id)}`
    try {
      if (asking.kind === "plan") {
        const { plan } = asking
        await api(`${at}/subscription`, { method: "POST", body: { rate_plan_id: plan.id, frequency: plan.frequency || "monthly" } })
        update(zone.id, {
          plan: plan.price > 0 ? plan.name : "", price: plan.price, currency: plan.currency, frequency: plan.frequency,
        })
        toast(`${zone.name} is on ${plan.name} now.`)
      } else {
        const { service } = asking
        await api(`${at}/services/${encodeURIComponent(service.key)}/activate`, { method: "POST" })
        update(zone.id, { services: [...zone.services, service.key].sort() })
        toast(service.activation === "toggle" ? `${service.name} is on for ${zone.name}.` : `${service.name} is asked for on ${zone.name}.`)
      }
      setAsking(null)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }

  return (
    <>
      {!canBuy && (
        <p className="mb-4 max-w-[560px] text-muted-foreground">Plans and services can't be bought here yet. Ask the platform's team.</p>
      )}
      <ul className="max-w-[720px] border-t border-border">
        {zones.map((zone) => (
          <ZoneRow
            key={zone.id}
            zone={zone}
            extras={extras.filter((s) => !zone.services.includes(s.key))}
            nameOf={nameOf}
            canChange={canChange}
            onPlan={(plan) => setAsking({ kind: "plan", zone, plan })}
            onService={(service) => setAsking({ kind: "service", zone, service })}
          />
        ))}
      </ul>
      <ConfirmDialog
        open={asking !== null}
        {...wordsFor(asking)}
        disabled={busy}
        onConfirm={confirm}
        onClose={() => setAsking(null)}
      />
    </>
  )
}

function wordsFor(asking: Asking | null): { title: string; text: string; confirm: string } {
  if (!asking) return { title: "", text: "", confirm: "" }
  const { zone } = asking
  if (asking.kind === "plan") {
    const { plan } = asking
    return {
      title: `Move ${zone.name} to ${plan.name}?`,
      text: plan.price > 0
        ? `Cloudflare bills ${priceOf(plan.price, plan.currency, plan.frequency)} for it from now on, through this platform.`
        : "Its paid plan ends, and so do the features that come with it.",
      confirm: "Change plan",
    }
  }
  const { service } = asking
  return service.activation === "toggle"
    ? {
        title: `Turn on ${service.name} for ${zone.name}?`,
        text: `${service.name} is billed by the traffic it routes, through this platform.`,
        confirm: "Turn on",
      }
    : {
        title: `Ask for ${service.name} on ${zone.name}?`,
        text: `The platform's team sets ${service.name} up and tells you its price. Nothing is billed before then.`,
        confirm: "Ask for it",
      }
}

function ZoneRow({
  zone, extras, nameOf, canChange, onPlan, onService,
}: {
  zone: AddonZone
  extras: AddonService[]
  nameOf: (key: string) => string
  canChange: boolean
  onPlan: (plan: ZonePlan) => void
  onService: (service: AddonService) => void
}) {
  const id = useId()
  const [plans, setPlans] = useState<ZonePlan[] | null>(null)
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState("")
  const chosen = extras.find((s) => s.key === picked) ?? extras[0]

  async function showPlans() {
    setOpen(!open)
    if (plans || open) return
    try {
      setPlans(await api<ZonePlan[]>(`/cloudflare/zones/${encodeURIComponent(zone.id)}/plans`))
    } catch (error) {
      setOpen(false)
      toast.error(reasonOf(error))
    }
  }

  return (
    <li aria-label={zone.name} className="border-b border-border py-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
        <div className="min-w-0 flex-1">
          <div className="font-medium wrap-anywhere">{zone.name}</div>
          <div className="text-[13px] text-muted-foreground">{planOf(zone)}</div>
          {zone.services.length === 0 ? (
            <div className="text-[13px] text-muted-foreground">No services turned on.</div>
          ) : (
            <ul className="flex flex-wrap gap-x-3 text-[13px]">
              {zone.services.map((key) => <li key={key}>{nameOf(key)}</li>)}
            </ul>
          )}
        </div>
        {canChange && <Button onClick={showPlans}>Change plan</Button>}
      </div>

      {canChange && open && plans && (
        <ul aria-label={`Plans for ${zone.name}`} className="mt-3 max-w-[480px] border-t border-border">
          {plans.map((plan) => (
            <li key={plan.id} className="flex flex-wrap items-center gap-3 border-b border-border py-2">
              <div className="mr-auto min-w-0">
                <div className="font-medium">{plan.name}</div>
                {plan.price > 0 && <div className="text-[13px] text-muted-foreground">{priceOf(plan.price, plan.currency, plan.frequency)}</div>}
              </div>
              {plan.is_subscribed ? (
                <span className="text-[13px] text-muted-foreground">Current plan</span>
              ) : plan.can_subscribe ? (
                <Button aria-label={`Choose ${plan.name}`} onClick={() => onPlan(plan)}>Choose</Button>
              ) : (
                <span className="text-[13px] text-muted-foreground">Ask the platform's team</span>
              )}
            </li>
          ))}
        </ul>
      )}

      {canChange && chosen && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <div className="grid gap-1.5">
            <label htmlFor={`${id}-service`} className="sr-only">Service for {zone.name}</label>
            <Select id={`${id}-service`} value={chosen.key} onChange={(event) => setPicked(event.target.value)}>
              {extras.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
            </Select>
          </div>
          <Button onClick={() => onService(chosen)}>Turn on</Button>
        </div>
      )}
    </li>
  )
}
