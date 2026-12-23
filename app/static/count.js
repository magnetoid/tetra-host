/* Counts opened pages for Analytics in the panel. No cookies, nothing is kept in the browser. */
(function () {
  "use strict"
  var me = document.currentScript, nav = navigator
  var app = me && me.getAttribute("data-app")
  if (!app || nav.webdriver || nav.globalPrivacyControl || nav.doNotTrack === "1") return
  var to = new URL("/api/count", me.src).href
  var last

  function opened(from) {
    var path = location.pathname
    if (path === last) return
    last = path
    try {
      fetch(to, {
        method: "POST", mode: "no-cors", credentials: "omit", keepalive: true,
        body: JSON.stringify({ app: app, path: path.slice(0, 500), from: (from || "").slice(0, 500) }),
      }).catch(function () {})
    } catch (_) {}
  }

  // Sites that change the page without loading it.
  ;["pushState", "replaceState"].forEach(function (name) {
    var before = history[name]
    history[name] = function () {
      var result = before.apply(this, arguments)
      opened()
      return result
    }
  })
  addEventListener("popstate", function () { opened() })
  // Back to a page that the browser had kept whole.
  addEventListener("pageshow", function (event) {
    if (event.persisted) { last = undefined; opened() }
  })

  function start() { opened(document.referrer) }
  // A page loaded ahead of time counts once it is looked at.
  if (document.prerendering) document.addEventListener("prerenderingchange", start, { once: true })
  else start()
})()
