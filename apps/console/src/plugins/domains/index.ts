import { Cloud, Globe } from "lucide-react"

import type { Screens } from "../registry"
import { CloudflareScreen } from "./cloudflare-screen"
import { dnsServices } from "./dns-services"
import { DnsTab } from "./dns-tab"
import { DomainsPage } from "./domains-page"
import { NewDomain } from "./new-domain"
import { ProjectDnsTab } from "./project-dns"
import { AppDomains } from "./app-domains"
import { WebTab } from "./web-tab"

export const icons = { "domains.domains": Globe, "domains.cloudflare": Cloud }

export const screens: Screens = {
  menu: { "domains.domains": DomainsPage },
  admin_sections: { "domains.cloudflare": CloudflareScreen },
  app_tabs: { "domains.domains": AppDomains },
  project_tabs: { "domains.dns": ProjectDnsTab },
  overview_services: { "domains.dns": dnsServices },
  domain_tabs: { "domains.dns": DnsTab, "domains.web": WebTab },
  new_items: { "domains.domain": NewDomain },
}
