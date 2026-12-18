import { later } from "@/components/shell/later"

import type { Screens } from "../registry"
import { MailTab } from "./mail-tab"

export const screens: Screens = {
  domain_tabs: { "mail.mail": MailTab },
  new_items: {
    "mail.mailbox": later("Mailbox", "Create an address on one of your domains.", "/domains"),
  },
}
