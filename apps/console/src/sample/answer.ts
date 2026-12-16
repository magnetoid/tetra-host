export type Answer = { status: number; body: unknown }

export const ok = (body: unknown, status = 200): Answer => ({ status, body })
export const refuse = (status: number, detail: string, more: object = {}): Answer => ({ status, body: { detail, ...more } })
