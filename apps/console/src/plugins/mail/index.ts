import { later } from "@/components/shell/later"

import type { Screens } from "../registry"

export const screens: Screens = {
  new_items: {
    "mail.mailbox": later("Mailbox", "Create an address on one of your domains.", "/domains"),
  },
}
