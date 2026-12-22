import type { Plan, PlanInput } from "@/contract/usage"

/** A plan as the text in its fields. */
export type PlanForm = Record<
  | "key" | "name" | "description" | "price" | "currency" | "apps" | "domains" | "mailboxes"
  | "mailStorageMb" | "vcpu" | "memoryMb" | "diskMb" | "order",
  string
>

/** What each field is called. In the order of the form. */
export const LABELS: Record<keyof PlanForm, string> = {
  key: "Key", name: "Name", description: "Description", price: "Price", currency: "Currency", apps: "Apps",
  domains: "Domains", mailboxes: "Mailboxes", mailStorageMb: "Mail storage (MB)", vcpu: "vCPU",
  memoryMb: "Memory (MB)", diskMb: "Disk (MB)", order: "Order in lists",
}

const NUMBERS = ["price", "apps", "domains", "mailboxes", "mailStorageMb", "vcpu", "memoryMb", "diskMb", "order"] as const
const WITH_PARTS: readonly string[] = ["price", "vcpu"]
/** Stricter than Number(), which also takes "", "1e3" and "0x10". */
const NUMBER = /^\d+(\.\d+)?$/

/** What to send, or the sentence that says what is wrong. */
export function toInput(form: PlanForm): PlanInput | string {
  const key = form.key.trim()
  const name = form.name.trim()
  if (!/^[a-z0-9][a-z0-9-]*$/.test(key)) return "The key may hold small letters, digits and dashes."
  if (!name) return "Give the plan a name."
  const n = {} as Record<(typeof NUMBERS)[number], number>
  for (const field of NUMBERS) {
    const typed = form[field].trim()
    if (!NUMBER.test(typed)) return `${LABELS[field]} must be a number, 0 or more.`
    n[field] = Number(typed)
    if (!WITH_PARTS.includes(field) && !Number.isInteger(n[field])) return `${LABELS[field]} must be a whole number.`
  }
  return {
    key, name,
    description: form.description.trim(),
    price_cents: Math.round(n.price * 100),
    currency: form.currency.trim().toLowerCase() || "usd",
    max_apps: n.apps, max_domains: n.domains, max_mailboxes: n.mailboxes, mail_storage_mb: n.mailStorageMb,
    cpu_millicores: Math.round(n.vcpu * 1000), mem_mb: n.memoryMb, disk_mb: n.diskMb, sort_order: n.order,
  }
}

export function fromPlan(plan: Plan): PlanForm {
  return {
    key: plan.key, name: plan.name, description: plan.description, price: String(plan.price_cents / 100),
    currency: plan.currency, apps: String(plan.max_apps), domains: String(plan.max_domains),
    mailboxes: String(plan.max_mailboxes), mailStorageMb: String(plan.mail_storage_mb),
    vcpu: String(plan.cpu_millicores / 1000), memoryMb: String(plan.mem_mb), diskMb: String(plan.disk_mb),
    order: String(plan.sort_order),
  }
}

export const NEW_PLAN: PlanForm = {
  key: "", name: "", description: "", price: "0", currency: "usd", apps: "", domains: "", mailboxes: "0",
  mailStorageMb: "0", vcpu: "", memoryMb: "", diskMb: "", order: "0",
}

/** An amount above 0 in dollars and cents, or null. */
export function dollarsOf(typed: string): number | null {
  const amount = /^\d+(\.\d{1,2})?$/.test(typed.trim()) ? Number(typed) : 0
  return amount > 0 ? amount : null
}
