import { later, laterPage } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  menu: {
    "domains.domains": laterPage("Domains", "Your domains", "Manage DNS records, and see which project each domain opens.", "/domains"),
  },
  project_tabs: {
    "domains.domains": later("Domains", "The addresses that open this project, and their certificates.", "/domains"),
  },
  new_items: {
    "domains.domain": later("Domain", "Connect a domain you own and point it at a project.", "/domains"),
  },
}
