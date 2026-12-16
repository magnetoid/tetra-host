import type { Role } from "@/contract/plugins"

/** Owners and admins change domains and their DNS. Members look. The server has the last word. */
export const canManage = (role: Role) => role !== "member"

/** Second-level names under which people register, such as example.co.uk. The server has the same list. */
const SECOND_LEVEL = new Set(["co", "com", "net", "org", "gov", "edu", "ac"])

/** Whether this is a domain itself and not a name under one. Many DNS providers refuse a CNAME there. */
export function isTop(hostname: string): boolean {
  const labels = hostname.split(".")
  const deep = labels.length > 2 && labels.at(-1)!.length === 2 && SECOND_LEVEL.has(labels.at(-2)!)
  return labels.length <= (deep ? 3 : 2)
}

/** What a typed name stands for: "www" and "www.acme.example." are the same under acme.example, "@" is the domain. */
export function fullName(typed: string, domain: string): string {
  const name = typed.trim().toLowerCase().replace(/\.+$/, "")
  if (!name || name === "@" || name === domain) return domain
  return name.endsWith(`.${domain}`) ? name : `${name}.${domain}`
}

/** Records in a zone file, counted as the server counts them. */
export function countRecords(zoneFile: string): number {
  return zoneFile.split("\n").map((line) => line.trim()).filter((line) => line && !/^[;$]/.test(line)).length
}
