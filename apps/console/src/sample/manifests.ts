import type { PluginManifest } from "@/contract/plugins"

import manifests from "./manifests.json"

/**
 * The plugins exactly as the backend declares them. tests/test_plugin_manifests.py in the
 * repository's root writes the file, and fails when it is out of date.
 */
export const MANIFESTS = manifests as PluginManifest[]

/** Off at first, so that the sample has something to switch on. */
export const STARTS_OFF = ["storage", "ai"]
