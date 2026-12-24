import type { Screens } from "../registry"
import { MailServices } from "./mail-services"
import { MailTab } from "./mail-tab"
import { NewMailbox } from "./new-mailbox"
import { ProjectMailTab } from "./project-mail-tab"

export const screens: Screens = {
  project_tabs: { "mail.mail": ProjectMailTab },
  overview_services: { "mail.mail": MailServices },
  domain_tabs: { "mail.mail": MailTab },
  new_items: {
    "mail.mailbox": NewMailbox,
  },
}
