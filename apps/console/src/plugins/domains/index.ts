import type { Screens } from "../registry"
import { DnsTab } from "./dns-tab"
import { DomainsPage } from "./domains-page"
import { NewDomain } from "./new-domain"
import { ProjectDomains } from "./project-domains"
import { WebTab } from "./web-tab"

export const screens: Screens = {
  menu: { "domains.domains": DomainsPage },
  project_tabs: { "domains.domains": ProjectDomains },
  domain_tabs: { "domains.dns": DnsTab, "domains.web": WebTab },
  new_items: { "domains.domain": NewDomain },
}
