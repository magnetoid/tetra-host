import { expect, it } from "vitest"

import { countRecords, fullName, isTop } from "./rules"

it.each([
  ["", "acme.example"], ["@", "acme.example"], ["acme.example.", "acme.example"], ["WWW", "www.acme.example"],
  ["www.acme.example", "www.acme.example"], ["_dmarc", "_dmarc.acme.example"], ["notacme.example", "notacme.example.acme.example"],
])("takes %j as %s", (typed, whole) => expect(fullName(typed, "acme.example")).toBe(whole))

it.each([
  ["acme.example", true], ["www.acme.example", false], ["acme.co.uk", true], ["www.acme.co.uk", false], ["shop.acme.uk", false],
])("knows whether %s is a domain itself", (name, top) => expect(isTop(name)).toBe(top))

it("counts the records of a zone file as the server does", () => {
  expect(countRecords("$ORIGIN acme.example.\n;; A\n\n@ 1 IN A 192.0.2.1\r\n  www 1 IN A 192.0.2.1\n")).toBe(2)
  expect(countRecords("")).toBe(0)
})
