/** For pages where a click counts: another site must not show them in a frame and lead a person to click there. */
export const NOT_IN_A_FRAME = [
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
  { key: "X-Frame-Options", value: "DENY" },
]
