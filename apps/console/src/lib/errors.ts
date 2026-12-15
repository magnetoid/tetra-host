/** The backend refused or failed. `message` is its reason, ready to show. */
export class ApiError extends Error {
  readonly status: number
  readonly body: unknown

  constructor(status: number, body: unknown) {
    const detail = (body as { detail?: unknown } | null)?.detail
    super(typeof detail === "string" ? detail : "Something went wrong. Try again.")
    this.name = "ApiError"
    this.status = status
    this.body = body
  }
}

/** No backend and no sample data. Real connections arrive with stage 2. */
export class NotConnectedError extends Error {
  constructor() {
    super("This console isn't connected to a server yet.")
    this.name = "NotConnectedError"
  }
}

export function isNotFound(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 404
}
