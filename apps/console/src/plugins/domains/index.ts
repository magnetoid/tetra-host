import { Globe } from "lucide-react"

import type { Screens } from "../registry"
import { DnsServices } from "./dns-services"
import { DnsTab } from "./dns-tab"
import { DomainsPage } from "./domains-page"
import { NewDomain } from "./new-domain"
import { ProjectDnsTab } from "./project-dns"
import { ProjectDomains } from "./project-domains"
import { WebTab } from "./web-tab"

export const icons = { "domains.domains": Globe }

export const screens: Screens = {
  menu: { "domains.domains": DomainsPage },
  app_tabs: { "domains.domains": ProjectDomains },
  project_tabs: { "domains.domains": ProjectDomains, "domains.dns": ProjectDnsTab },
  overview_services: { "domains.dns": DnsServices },
  domain_tabs: { "domains.dns": DnsTab, "domains.web": WebTab },
  new_items: { "domains.domain": NewDomain },
}
