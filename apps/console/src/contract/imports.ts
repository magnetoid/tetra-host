export type ImportSummary = {
  id: string
  project: string
  state: string
  services: string[]
  volumes: string[]
  actions: string[]
  service_states?: Record<string, string>
}

export type ImportDetail = ImportSummary & { log: string; controls?: Record<string, string[]> }
