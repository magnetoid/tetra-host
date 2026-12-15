import { describe, expect, it } from "vitest"

import { parseVariables } from "./parse-variables"

const read = (text: string) => Object.fromEntries(parseVariables(text).variables.map((v) => [v.key, v.value]))

describe("parseVariables", () => {
  it("reads what .env files hold", () => {
    expect(
      read(
        [
          "# settings", "", "PLAIN=one", "export SPACED = two words ", "EMPTY=", "URL=https://x.example/?a=1#top",
          "NOTE=three # a remark", `DOUBLE="a \\"b\\" \\n c # kept"`, "SINGLE='$raw \\n'", "REF=${{data.url}}", "PLAIN=last",
        ].join("\r\n"),
      ),
    ).toEqual({
      PLAIN: "last", SPACED: "two words", EMPTY: "", URL: "https://x.example/?a=1#top", NOTE: "three",
      DOUBLE: 'a "b" \n c # kept', SINGLE: "$raw \\n", REF: "${{data.url}}",
    })
  })

  it("reads a value over several lines", () => {
    expect(read('KEY="-----BEGIN-----\nabc\n-----END-----"\nNEXT=1')).toEqual({
      KEY: "-----BEGIN-----\nabc\n-----END-----", NEXT: "1",
    })
  })

  it.each([
    ["A=1\njust words", "Line 2 has no = in it."],
    ["2A=1", "Line 1 has a name that can't be used."],
    ["=1", "Line 1 has a name that can't be used."],
    ['A=1\nB="open\nC=3', `Line 2 starts with " but doesn't end with it.`],
  ])("says which line it can't read", (text, problem) => {
    expect(parseVariables(text)).toEqual({ variables: [], problem })
  })
})
