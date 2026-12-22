import type { Screens } from "../registry"
import { NewBucket } from "./new-bucket"
import { StorageCard } from "./storage-card"
import { StorageSection } from "./storage-section"
import { TeamBuckets } from "./team-buckets"

export const screens: Screens = {
  overview_cards: {
    "storage.storage": StorageCard,
  },
  project_settings: {
    "storage.storage": StorageSection,
  },
  team_settings: {
    "storage.storage": TeamBuckets,
  },
  new_items: {
    "storage.storage": NewBucket,
  },
}
