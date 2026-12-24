import type { Screens } from "../registry"
import { MailTab } from "./mail-tab"
import { NewMailbox } from "./new-mailbox"
import { ProjectMailTab } from "./project-mail-tab"

export const screens: Screens = {
  project_tabs: { "mail.mail": ProjectMailTab },
  domain_tabs: { "mail.mail": MailTab },
  new_items: {
    "mail.mailbox": NewMailbox,
  },
}
