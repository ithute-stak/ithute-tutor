// Loopback browser checks only. No school API request may be retried here.
const assert = require("node:assert/strict")
const {execFileSync} = require("node:child_process")

// Playwright can include the entire request (including cookies) in a
// route.fetch rejection. Carry only a fixed reason into the runner log.
async function fetchFixture(route, timeout) {
  const url = new URL(route.request().url())
  assert.ok(["https://127.0.0.1:3218","https://127.0.0.1:3219"].includes(url.origin))
  assert.ok(url.pathname.startsWith("/api/"))
  assert.ok(Number.isInteger(timeout) && timeout>0 && timeout<=7000)
  try {
    return await route.fetch({timeout,maxRetries:0,maxRedirects:0})
  } catch (error) {
    const reason = error.name==="TimeoutError" ? "timeout" :
      error.name==="TargetClosedError" ? "page closed" : "request failed"
    throw new Error("Isolated API fixture: "+reason)
  }
}

async function localPage(route) {
  const request = route.request()
  const url = new URL(request.url())
  assert.ok(["https://127.0.0.1:3218","https://127.0.0.1:3219"].includes(url.origin))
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
  const probe = {
    request:()=>({url:()=>"https://127.0.0.1:3218/api/example"}),
    async fetch(options){
      hits++
      assert.deepEqual(options,{timeout:6000,maxRetries:0,maxRedirects:0})
      throw Object.assign(Error("cookie: synthetic-marker"),{name:"TargetClosedError"})
    }
  }
  await assert.rejects(fetchFixture(probe,6000),error=>
    error.message==="Isolated API fixture: page closed" && !error.stack.includes("synthetic-marker") && !error.cause)
  assert.equal(hits,1)
  await assert.rejects(fetchFixture({...probe,request:()=>({url:()=>"https://other.invalid/api/example"})},6000),assert.AssertionError)
  assert.equal(hits,1)
  console.log("PASS isolated API fixture failures omit request headers and never retry")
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

async function guardianSwitch() {
  const {chromium} = require("playwright-core")
  const origin = "https://127.0.0.1:3219"
  const fixture = JSON.parse(require("node:fs").readFileSync(0, "utf8"))
  const browser = await chromium.launch({channel:"chrome", headless:true})
  let phase = "initial portal"
  try {
    const context = await browser.newContext({ignoreHTTPSErrors:true, serviceWorkers:"block",
      viewport:{width:390,height:820}, timezoneId:"Africa/Maseru"})
    const select = value => context.addCookies([{name:"__Host-tutor-school-session",value,
      url:origin+"/",secure:true,httpOnly:true,sameSite:"Strict"}])
    const page = await context.newPage()
    page.setDefaultTimeout(7000)
    let writes=0, reads=0, failed=false, publication, downloads=0
    const base = "/api/academic/report-cards/"+fixture.child+"/"+fixture.term
    await context.routeWebSocket("**/*",socket=>socket.close())
    page.on("pageerror",()=>{failed=true})
    await context.route("**/*", async route=>{
      const req=route.request()
      const url=new URL(req.url())
      const path=url.pathname
      if(url.origin!==origin)return route.abort()
      try {
        if(req.method()!=="GET"){
          writes++
          assert.equal(req.method(),"POST")
          assert.equal(path,base+"/confirm")
          assert.equal(req.headers()["x-tutor-expected-actor"],fixture.first)
          // The write never reached the server. The separate proxy case
          // covers the opposite outcome, a lost response after commit.
          return await route.abort("internetdisconnected")
        }
        if(path==="/api/academic/report-cards/"+fixture.child+"/pdf"){
          assert.equal(req.headers()["x-tutor-expected-actor"],fixture.child)
          assert.equal(url.searchParams.get("term_id"),fixture.term)
          assert.equal(url.searchParams.get("publication"),publication)
          downloads++
          return await route.continue()
        }
        if(path===base+"/receipt"){
          reads++
          assert.equal(req.headers()["x-tutor-expected-actor"],fixture.first)
          const response=await fetchFixture(route,5000)
          assert.equal(response.status(),200)
          assert.equal(response.headers()["x-tutor-user-id"],fixture.first)
          assert.equal((await response.json()).confirmed,false)
          await response.dispose()
          return await route.abort("internetdisconnected")
        }
        if(/^\/api\/(auth|schools|portal)(\/|$)/.test(path))return await route.continue()
        if(path==="/api/workspace/dashboard")return await route.fulfill({json:{
          pins:[],widgets:[],theme:"light",audience:"admin",
          layout:{notifications:false,mobile:false,priority:[],pins_enabled:false}
        }})
        if(path.startsWith("/api/"))return await route.fulfill({json:[]})
        await route.fulfill({response:await localPage(route)})
      } catch {
        failed=true
        await route.abort().catch(()=>{})
      }
    })
    async function portal(actor,confirmed) {
      const response=await page.waitForResponse(origin+"/api/portal/me")
      assert.equal(response.status(),200)
      assert.equal(response.headers()["x-tutor-user-id"],actor)
      const data=await response.json()
      if(actor===fixture.child){
        assert.equal(data.portal,"student")
        assert.equal(data.student_id,actor)
        assert.equal(data.reports.length,1)
        assert.equal(data.reports[0].id,fixture.term)
        assert.equal(data.reports[0].publication,publication)
        assert.ok(!Object.hasOwn(data.reports[0],"confirmed"))
        return
      }
      const {children}=data
      assert.equal(children.length,1)
      assert.equal(children[0].student_id,fixture.child)
      const reports=children[0].reports
      assert.equal(reports.length,1)
      assert.equal(reports[0].id,fixture.term)
      assert.equal(reports[0].confirmed,confirmed)
      assert.ok(reports[0].publication)
      publication=reports[0].publication
      assert.equal(children[0].results.length,0)
    }
    await select(fixture.before)
    await Promise.all([portal(fixture.first,false),page.goto(origin+"/dashboard?family=results")])
    phase="lost confirmation"
    const confirm={name:"Confirm receipt",exact:true}
    await page.getByRole("button",confirm).press("Enter")
    await page.getByRole("dialog",confirm).getByRole("button",confirm).press("Enter")
    const retry=page.getByRole("button",{name:"Check receipt status",exact:true})
    await retry.waitFor()
    await page.waitForFunction(el=>document.activeElement===el,await retry.elementHandle(),{timeout:3000})
    assert.equal(await page.getByText("Receipt confirmed",{exact:true}).count(),0)
    assert.deepEqual([writes,reads,failed],[1,1,false])
    phase="changed guardian"
    await select(fixture.after)
    await Promise.all([portal(fixture.second,true),page.keyboard.press("Enter")])
    await page.getByText("Receipt confirmed",{exact:true}).waitFor()
    assert.equal(await retry.count(),0)
    assert.equal(await page.getByRole("button",confirm).count(),0)
    assert.deepEqual([writes,reads,failed],[1,1,false])
    console.log("PASS isolated Chrome TLS, released report without marks, offline retry changed guardian without replay")
    phase="learner download"
    await select(fixture.learner)
    await Promise.all([portal(fixture.child),page.goto(origin+"/dashboard?learn=results")])
    const download=page.getByRole("button",{name:/^Download First .* report$/})
    await download.waitFor()
    assert.equal(await page.getByRole("button",confirm).count(),0)
    assert.equal(await page.getByText("Receipt confirmed",{exact:true}).count(),0)
    const [file]=await Promise.all([page.waitForEvent("download"),download.press("Enter")])
    assert.equal(file.suggestedFilename(),"report-"+fixture.term+".pdf")
    await file.delete()
    await page.waitForFunction(el=>document.activeElement===el&&!el.hasAttribute("aria-busy"),
      await download.elementHandle(),{timeout:3000})
    assert.deepEqual([writes,reads,downloads,failed],[1,1,1,false])
    console.log("PASS learner Chrome TLS, versioned download without marks, no guardian status or confirmation")

    phase="offline learner"
    // Capture the node before the session cover removes it from the accessibility tree.
    const oldButton=await download.elementHandle()
    await page.route(origin+"/api/schools/workspace",route=>route.abort("internetdisconnected"),{times:1})
    await page.evaluate(()=>{
      window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
      window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
    })
    const again=page.getByRole("dialog",{name:"School session"}).getByRole("button",{name:"Try again"})
    await again.waitFor()
    assert.ok(!await download.isVisible())
    await oldButton.evaluate(button=>{
      if(!button.isConnected||getComputedStyle(button).visibility!=="hidden")throw Error("Missing cover")
      function observe(){
        if(button.isConnected&&button.getClientRects().length&&getComputedStyle(button).visibility==="visible")
          sessionStorage.setItem("visible-old-report","yes")
        requestAnimationFrame(observe)
      }
      requestAnimationFrame(observe)
    })
    phase="withdrawn learner"
    const fs=require("node:fs")
    const ack=Buffer.alloc(1)
    assert.equal(fs.writeSync(fixture.syncFd,Buffer.from("?")),1)
    assert.equal(fs.readSync(fixture.syncFd,ack,0,1,null),1)
    assert.equal(ack.toString(),"!")
    const [updated,denied]=await Promise.all([
      page.waitForResponse(origin+"/api/schools/workspace"),
      page.waitForResponse(origin+"/api/portal/me"),
      again.press("Enter")
    ])
    assert.equal(updated.headers()["x-tutor-user-id"],fixture.child)
    assert.equal(updated.status(),200)
    assert.equal(denied.status(),404)
    await page.getByRole("alert").filter({hasText:"contact your school office"}).waitFor()
    assert.equal(await download.count(),0)
    assert.equal(await page.evaluate(()=>sessionStorage.getItem("visible-old-report")),null)
    assert.deepEqual([writes,reads,downloads,failed],[1,1,1,false])
    console.log("PASS learner Chrome TLS, retry after withdrawal, same session, no stale report or replay")
  } catch (e) {
    // No cookies, headers or response bodies in CI diagnostics.
    console.error("Guardian fixture failed",phase,e.name,e.stack?.split("\n").find(x=>x.includes("at guardianSwitch"))?.trim())
    process.exitCode=1
  } finally {
    await browser.close()
  }
}

module.exports = {localPage,focusChrome,verifyIsolation,fetchFixture}
if (require.main===module) {
  if(process.argv[2]==="--guardian") guardianSwitch().catch(()=>{console.error("Guardian setup failed");process.exitCode=1})
  else verifyIsolation().catch(error=>{console.error(error);process.exitCode=1})
}
