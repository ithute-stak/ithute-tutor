// Loopback browser checks only. No school API request may be retried here.
const assert = require("node:assert/strict")
const {execFileSync} = require("node:child_process")

async function localPage(route) {
  const request = route.request()
  const url = new URL(request.url())
  assert.equal(url.origin,"https://127.0.0.1:3218")
  assert.equal(request.method(),"GET")
  assert.ok(!/^\/api(?:\/|$)/.test(url.pathname))
  const options = {
    url:"http://127.0.0.1:3217" + url.pathname + url.search,
    headers:{cookie:"",authorization:""}, maxRedirects:0, maxRetries:0, timeout:6500
  }
  try {
    return await route.fetch(options)
  } catch (error) {
    if (!url.pathname.startsWith("/_next/static/") ||
        !/\b(?:ECONNRESET|socket hang up)\b/i.test(error.message)) throw error
    // A pooled connection can close during a static chunk request.
    // Let a second failure propagate and never retry an HTTP status.
    return route.fetch(options)
  }
}

function xdotool(args) {
  return execFileSync("xdotool",args,{timeout:3500,encoding:"utf8",stdio:["ignore","pipe","pipe"]})
}

async function focusChrome(run=xdotool) {
  for (let attempt=0; attempt<2; attempt++) {
    try {
      const ids = run(["search","--sync","--onlyvisible","--class","chrome"]).trim().split("\n")
      const id = ids.at(-1)
      assert.match(id,/^[0-9]+$/)
      run(["windowactivate","--sync",id])
      return
    } catch (error) {
      // A short-lived X window can vanish between enumeration and focus.
      // Re-enumerate once. A timeout or different error is still fatal.
      if (attempt || error.signal || !/\bBadWindow\b/.test(String(error.stderr))) throw error
      await new Promise(resolve=>setTimeout(resolve,100))
    }
  }
}

async function verifyIsolation() {
  const css = "/_next/static/chunks/test.css?v=1"
  const origin = "https://127.0.0.1:3218"
  let hits = 0
  const stub = (path,method="GET",failure="socket hang up",recover=false) => ({
    request:()=>({method:()=>method,url:()=>origin+path}),
    async fetch(options) {
      hits++
      assert.equal(options.url,"http://127.0.0.1:3217"+path)
      assert.deepEqual(options.headers,{cookie:"",authorization:""})
      assert.deepEqual([options.maxRetries,options.maxRedirects,options.timeout],[0,0,6500])
      if (recover && hits===2) return "ok"
      throw Error(failure)
    }
  })
  assert.equal(await localPage(stub(css,"GET","socket hang up",true)),"ok")
  assert.equal(hits,2)
  hits=0
  await assert.rejects(localPage(stub(css,"GET","ECONNRESET")),/ECONNRESET/)
  assert.equal(hits,2)
  hits=0
  await assert.rejects(localPage(stub("/dashboard")),/socket hang up/)
  await assert.rejects(localPage(stub(css,"GET","timeout")),/timeout/)
  assert.equal(hits,2)
  hits=0
  await assert.rejects(localPage(stub("/api/auth/me")),assert.AssertionError)
  await assert.rejects(localPage(stub(css,"POST")),assert.AssertionError)
  assert.equal(hits,0)
  const bad = Object.assign(Error("window gone"),{stderr:"BadWindow"})
  let searches=0
  await focusChrome(([command,,id])=>{
    if (command==="search") return String(++searches)
    if (id==="1") throw bad
    assert.equal(id,"2")
  })
  assert.equal(searches,2)
  searches=0
  await assert.rejects(focusChrome(()=>{searches++;throw bad}),/window gone/)
  assert.equal(searches,2)
  await assert.rejects(focusChrome(()=>{searches++;throw Error("no display")}),/no display/)
  assert.equal(searches,3)
  console.log("PASS isolated browser retries, only static GET resets and vanished X windows")
}

module.exports = {localPage,focusChrome,verifyIsolation}
if (require.main===module) verifyIsolation().catch(error=>{console.error(error);process.exitCode=1})
