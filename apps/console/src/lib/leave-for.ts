/** Load another page from scratch, so that nothing of the previous session stays in memory. */
export function leaveFor(address: string): void {
  window.location.assign(address)
}
