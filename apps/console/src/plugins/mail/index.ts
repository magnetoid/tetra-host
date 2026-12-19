import type { Screens } from "../registry"
import { MailTab } from "./mail-tab"
import { NewMailbox } from "./new-mailbox"

export const screens: Screens = {
  domain_tabs: { "mail.mail": MailTab },
  new_items: {
    "mail.mailbox": NewMailbox,
  },
}
