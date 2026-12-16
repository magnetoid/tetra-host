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

/** The backend is down, too slow or not where it should be. */
export class UnreachableError extends Error {
  constructor(options?: ErrorOptions) {
    super("The server didn't answer. Try again.", options)
    this.name = "UnreachableError"
  }
}

/** Asked for something that so far exists only as sample data. Goes away when stage 4 builds what plugins show. */
export class NotBuiltError extends Error {
  constructor() {
    super("This screen isn't built yet.")
    this.name = "NotBuiltError"
  }
}

export function isNotFound(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 404
}
