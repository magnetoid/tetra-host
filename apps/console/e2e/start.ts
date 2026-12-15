import { expect, test as base } from "@playwright/test"

/** Every test starts from the same sample data. */
export const test = base.extend<{ sampleData: void }>({
  sampleData: [
    async ({ request }, use) => {
      expect((await request.post("/api/sample/reset")).status()).toBe(204)
      await use()
    },
    { auto: true },
  ],
})

export { expect }
