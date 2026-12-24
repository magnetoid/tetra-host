import type { Screens } from "../registry"
import { NewBucket } from "./new-bucket"
import { StorageServices } from "./storage-services"
import { StorageTab } from "./storage-tab"
import { TeamBuckets } from "./team-buckets"

export const screens: Screens = {
  overview_services: {
    "storage.storage": StorageServices,
  },
  project_tabs: {
    "storage.storage": StorageTab,
  },
  team_settings: {
    "storage.storage": TeamBuckets,
  },
  new_items: {
    "storage.storage": NewBucket,
  },
}
