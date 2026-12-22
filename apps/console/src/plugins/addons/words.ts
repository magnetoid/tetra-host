const PER: Record<string, string> = { weekly: "a week", monthly: "a month", quarterly: "a quarter", yearly: "a year" }

/** "$20 a month", "15 EUR a year". */
export function priceOf(price: number, currency: string, frequency: string): string {
  const amount = currency === "USD" || currency === "" ? `$${price}` : `${price} ${currency}`
  return [amount, PER[frequency] ?? frequency].filter(Boolean).join(" ")
}

/** "Pro plan, $20 a month", or "Free plan". */
export function planOf({ plan, price, currency, frequency }: { plan: string; price: number; currency: string; frequency: string }) {
  if (!plan) return "Free plan"
  const name = /\bplan$/i.test(plan) ? plan : `${plan} plan`
  return price > 0 ? `${name}, ${priceOf(price, currency, frequency)}` : name
}
