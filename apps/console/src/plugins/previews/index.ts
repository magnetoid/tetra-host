import { Handshake, LifeBuoy, Palette, Server, Timer } from "lucide-react"

import type { Screens } from "../registry"
import { AccessScreen } from "./access"
import { AlertsScreen } from "./alerts"
import { ApprovalsScreen } from "./approvals"
import { AvailabilityScreen } from "./availability"
import { BillingScreen } from "./billing"
import { BrandingScreen } from "./branding"
import { CompanyScreen } from "./company"
import { RecoveryScreen } from "./recovery"
import { ResellersScreen } from "./resellers"
import { ServersScreen } from "./servers"
import { SignInRulesScreen } from "./sign-in-rules"
import { WordPressScreen } from "./wordpress"

export const icons = {
  "previews.recovery": LifeBuoy, "previews.servers": Server, "previews.resellers": Handshake, "previews.branding": Palette,
  "previews.availability": Timer,
}

export const screens: Screens = {
  team_settings: {
    "previews.access": AccessScreen,
    "previews.sign-in": SignInRulesScreen,
    "previews.alerts": AlertsScreen,
    "previews.billing": BillingScreen,
    "previews.company": CompanyScreen,
  },
  admin_sections: {
    "previews.recovery": RecoveryScreen,
    "previews.servers": ServersScreen,
    "previews.resellers": ResellersScreen,
    "previews.branding": BrandingScreen,
    "previews.availability": AvailabilityScreen,
  },
  project_settings: {
    "previews.approvals": ApprovalsScreen,
  },
  app_settings: {
    "previews.wordpress": WordPressScreen,
  },
}
