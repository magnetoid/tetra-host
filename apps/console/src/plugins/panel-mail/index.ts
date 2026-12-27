import { Mail } from "lucide-react"

import type { Screens } from "../registry"
import { EmailScreen } from "./email-screen"

export const icons = { "panel-mail.email": Mail }

export const screens: Screens = {
  admin_sections: {
    "panel-mail.email": EmailScreen,
  },
}
