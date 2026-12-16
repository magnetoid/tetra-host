import type { Address, DnsRecord } from "@/contract/domains"

/** An address that opens its app, changed into what a test needs. */
export const address = (more: Partial<Address> = {}): Address => ({
  id: "a1", project: "web", hostname: "www.acme.example", status: "verified", txt_name: "_tetra-challenge.www.acme.example",
  txt_value: "token", cname_target: "edge.tetra.example", state: "live", points_here: true, certificate: "active", reason: "", ...more,
})

export const waiting = (more: Partial<Address> = {}) =>
  address({ status: "pending", state: "waiting", points_here: null, certificate: "waiting", reason: "Add the TXT record.", ...more })

export const dnsRecord = (more: Partial<DnsRecord> = {}): DnsRecord => ({
  id: "r1", type: "A", name: "www.acme.example", content: "192.0.2.1", ttl: 300, proxied: false, priority: null, ...more,
})
